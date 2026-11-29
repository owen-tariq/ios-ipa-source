#!/usr/bin/env python3
"""Package a rootless iOS add-on as a standard Debian archive."""
import gzip
import io
import plistlib
import tarfile
from pathlib import Path

def tar_gz(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data, mode in files:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            archive.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)

control = """Package: com.owentariq.blinkermodern
Name: Blinker Modern
Version: 0.1.0
Architecture: iphoneos-arm64
Description: Safari-inspired native toolbar for Blinker Fluid 0.3.2. Does not modify the Chromium engine.
Maintainer: Blinker Modern
Section: Tweaks
Depends: firmware (>= 14.0), mobilesubstrate
"""
bundle_ids = ["com.nodesclock.blinkerfluid.jit", "com.nodesclock.blinkerfluid", "com.nodesclock.blinkerfluid.ios12.jit"]
filter_plist = plistlib.dumps({"Filter": {"Bundles": bundle_ids}})
prefix = "./var/jb/Library/MobileSubstrate/DynamicLibraries/"
dylib = Path("package/BlinkerModern.dylib").read_bytes()
assert len(dylib) > 4096
members = [
    ("debian-binary", b"2.0\n"),
    ("control.tar.gz", tar_gz([("./control", control.encode(), 0o644)])),
    ("data.tar.gz", tar_gz([(prefix + "BlinkerModern.dylib", dylib, 0o755),
                            (prefix + "BlinkerModern.plist", filter_plist, 0o644)]))
]
with Path("BlinkerModern_0.1.0_iphoneos-arm64.deb").open("wb") as out:
    out.write(b"!<arch>\n")
    for name, data in members:
        hdr = f"{name+'/':<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n"
        assert len(hdr) == 60
        out.write(hdr.encode("ascii"))
        out.write(data)
        if len(data) % 2:
            out.write(b"\n")
