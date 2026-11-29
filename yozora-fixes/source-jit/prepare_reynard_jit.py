#!/usr/bin/env python3
"""Prepare a source-level Yozora v2.0.2 JIT experiment.

Inspired by Reynard's pre-iOS-26 checked mprotect and cache maintenance,
but uses WebKit's own non-generated writer, preserving the separated W^X heaps.
Only operate on the pinned, already verified upstream source tree. This is an
experimental diagnostic, NOT a device-tested fix or a binary IPA patch.
"""
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import sys

GROUP = "webkit-yozora-jit-ios15-diagnostic"
PLATFORM = "Source/WTF/wtf/PlatformUse.h"
ALLOCATOR = "Source/JavaScriptCore/jit/ExecutableAllocator.cpp"
EXPECTED = {
    PLATFORM: "a0825636227b8b4ceb94a37847913cfba6a98704184f1af9d731ea2a627559af",
    ALLOCATOR: "5cebabd43a5622ea26f9d2c7df1a7d126abc351a8b769a5f3af697b14debbda7",
}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def one(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError("Unexpected upstream source anchor: " + old)
    return text.replace(old, new, 1)

def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: prepare_reynard_jit.py YOZORA_CHECKOUT PRISTINE_WEBKIT_TREE")
    root, tree = [Path(x).resolve() for x in sys.argv[1:]]
    source = json.loads((root / "core/source.json").read_text())
    if source["upstream_commit"] != "eb74cd57254e5b9738fbaa5ad13df320a68a7119":
        raise SystemExit("Unsupported WebKit source; review before adapting")
    manifest = root / "core/patches/sources.json"
    groups = json.loads(manifest.read_text())
    if GROUP in groups:
        raise SystemExit("Experiment already installed; use clean checkout")
    # Apply original pinned patches, including verified fetched Darwin/network files.
    for group in ("webkit-ios", "webkit-yozora", "webkit-yozora-ios", "webkit-yozora-dns",
                  "webkit-yozora-gcm", "webkit-yozora-jit", "webkit-yozora-metal"):
        subprocess.run([sys.executable, str(root / "scripts/apply_core_patches.py"), str(tree), group], check=True)

    old = {p: (tree / p).read_bytes() for p in EXPECTED}
    for p, b in old.items():
        if digest(b) != EXPECTED[p]:
            raise RuntimeError("Unexpected patched upstream hash: " + p)
    # Keep the separate W^X allocator. Use WebKit's existing ordinary C writer
    # instead of executing the generated write thunk on the first JIT write.
    # The generic path keeps the writable alias address in JSC config rather
    # than concealing it in execute-only code; this is a security trade-off.
    platform = one(old[PLATFORM].decode(),
        "#if OS(DARWIN) && CPU(ARM64) && HAVE(REMAP_JIT)\n#define USE_EXECUTE_ONLY_JIT_WRITE_FUNCTION 1",
        "#if OS(DARWIN) && CPU(ARM64) && HAVE(REMAP_JIT) && !PLATFORM(YOZORA)\n#define USE_EXECUTE_ONLY_JIT_WRITE_FUNCTION 1")
    alloc = old[ALLOCATOR].decode()
    alloc = one(alloc, '#include <mach/mach.h>',
        '#include <mach/mach.h>\n#if PLATFORM(YOZORA) && CPU(ARM64)\n#include <sys/mman.h>\n#include <libkern/OSCacheControl.h>\n#endif')
    # Like Reynard, verify the requested protection using mprotect.
    # Leave the maximum protection limits and remap model unchanged.
    alloc = one(alloc,
        "result = vm_protect(mach_task_self(), reinterpret_cast<vm_address_t>(jitBase), jitSize, false, VM_PROT_READ | VM_PROT_EXECUTE);",
        "result = mprotect(jitBase, jitSize, PROT_READ | PROT_EXEC);")
    alloc = one(alloc,
        "result = vm_protect(mach_task_self(), static_cast<vm_address_t>(writableAddr), jitSize, true, VM_PROT_READ | VM_PROT_WRITE);\n    RELEASE_ASSERT(!result);",
        "result = vm_protect(mach_task_self(), static_cast<vm_address_t>(writableAddr), jitSize, true, VM_PROT_READ | VM_PROT_WRITE);\n    RELEASE_ASSERT(!result);\n#if PLATFORM(YOZORA)\n    result = mprotect(reinterpret_cast<void*>(writableAddr), jitSize, PROT_READ | PROT_WRITE);\n    RELEASE_ASSERT_WITH_MESSAGE(!result, \"Yozora: cannot establish writable JIT alias\");\n#endif")
    # Flush data cache on the actual writable alias and invalidate instruction
    # cache on its executable counterpart, as Reynard does with mirrored pages.
    alloc = one(alloc,
        "memcpy((void*)(g_jscConfig.startOfFixedWritableMemoryPool + offset), data, dataSize);",
        """memcpy((void*)(g_jscConfig.startOfFixedWritableMemoryPool + offset), data, dataSize);
#if PLATFORM(YOZORA) && CPU(ARM64)
    sys_dcache_flush(reinterpret_cast<void*>(g_jscConfig.startOfFixedWritableMemoryPool + offset), dataSize);
    sys_icache_invalidate(reinterpret_cast<void*>(reinterpret_cast<uintptr_t>(g_jscConfig.startExecutableMemory) + offset), dataSize);
#endif""")
    new = {PLATFORM: platform.encode(), ALLOCATOR: alloc.encode()}
    patch = "".join("".join(difflib.unified_diff(old[p].decode().splitlines(True), new[p].decode().splitlines(True),
        fromfile="a/" + p, tofile="b/" + p)) for p in new)
    path = root / "core/patches" / (GROUP + ".patch")
    path.write_text(patch)
    groups[GROUP] = [{"path": p, "before": digest(old[p]), "after": digest(new[p])} for p in new]
    manifest.write_text(json.dumps(groups, indent=2) + "\n")
    builder = root / "scripts/build_webcore_ios.sh"
    s = builder.read_text()
    s = one(s, "webkit-yozora-jit webkit-yozora-metal; do", "webkit-yozora-jit webkit-yozora-metal " + GROUP + "; do")
    builder.write_text(s)
    subprocess.run([sys.executable, str(root / "scripts/apply_core_patches.py"), str(tree), GROUP], check=True)
    for p, b in new.items():
        assert digest((tree / p).read_bytes()) == digest(b), p
    print("Verified source patch applied. No compilation or on-device JIT verification performed.")
    print("Build with upstream meow build ipa-arm64 after installing its documented toolchain.")
    print("For TrollStore sign without dynamic-codesigning, retaining get-task-allow.")
    print("Do not ship this diagnostic as a production browser until reviewed and tested.")

if __name__ == "__main__":
    main()
