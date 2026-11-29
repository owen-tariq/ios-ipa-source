// Blinker Modern — original Safari-inspired native UI add-on.
// GPL-3.0-or-later. Targets Blinker Fluid v0.3.2's native controller.
// Does not change JIT, entitlements, V8, networking, page content, or storage.
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#import <objc/message.h>

static IMP originalLoad, originalBackground, originalDarkMode;
static char installedKey, tabKey;

static id Read(id obj, NSString *name, Class expected) {
    SEL sel = NSSelectorFromString(name);
    if (![obj respondsToSelector:sel]) return nil;
    id value = ((id (*)(id, SEL))objc_msgSend)(obj, sel);
    return [value isKindOfClass:expected] ? value : nil;
}

static void BFApplyChromeStyle(id controller) {
    UIStackView *stack = Read(controller, @"toolbarContentView", UIStackView.class);
    UITextField *field = Read(controller, @"urlField", UITextField.class);
    UIStackView *outer = Read(controller, @"toolbarBackgroundView", UIStackView.class);
    UIView *paint = Read(controller, @"toolbarPaintView", UIView.class);
    if (!stack || !field || !outer) return;

    // Keep the native controls; use iOS semantic colors rather than a hardcoded
    // web page overlay. Private mode, theme preferences and page state are
    // unchanged; the existing private-mode label and controls remain.
    UIColor *surface = UIColor.systemBackgroundColor;
    UIColor *fieldFill = UIColor.secondarySystemBackgroundColor;
    UIColor *ink = UIColor.labelColor;
    outer.backgroundColor = surface;
    outer.layer.backgroundColor = surface.CGColor;
    stack.backgroundColor = surface;
    stack.layer.backgroundColor = surface.CGColor;
    paint.backgroundColor = surface;
    field.backgroundColor = fieldFill;
    field.textColor = ink;
    field.tintColor = UIColor.systemBlueColor;
    field.font = [UIFont systemFontOfSize:16 weight:UIFontWeightMedium];
    field.layer.cornerRadius = 13;
    field.layer.cornerCurve = kCACornerCurveContinuous;
    field.clipsToBounds = YES;
    for (NSString *name in @[@"backButton", @"forwardButton", @"reloadOrStopButton", @"menuButton"]) {
        UIButton *button = Read(controller, name, UIButton.class);
        button.tintColor = ink;
        button.imageView.tintColor = ink;
        [button setTitleColor:ink forState:UIControlStateNormal];
        [button setTitleColor:UIColor.tertiaryLabelColor forState:UIControlStateDisabled];
    }
    UIButton *tabs = objc_getAssociatedObject(controller, &tabKey);
    tabs.tintColor = ink;
    tabs.accessibilityLabel = @"Tabs";
}

static void InstallLayout(id controller) {
    if (objc_getAssociatedObject(controller, &installedKey)) {
        BFApplyChromeStyle(controller);
        return;
    }
    UIStackView *stack = Read(controller, @"toolbarContentView", UIStackView.class);
    UITextField *field = Read(controller, @"urlField", UITextField.class);
    UIButton *back = Read(controller, @"backButton", UIButton.class);
    UIButton *forward = Read(controller, @"forwardButton", UIButton.class);
    UIButton *reload = Read(controller, @"reloadOrStopButton", UIButton.class);
    UIButton *menu = Read(controller, @"menuButton", UIButton.class);
    if (!stack || !field || !back || !forward || !reload || !menu ||
        ![controller respondsToSelector:NSSelectorFromString(@"showTabSwitcher")]) return;
    NSArray *old = @[back, forward, reload, menu, field];
    if (stack.arrangedSubviews.count != old.count) return;
    for (UIView *view in old) {
        if (![stack.arrangedSubviews containsObject:view]) return;
    }
    // Remove only the stock toolbar-height relation; retain safe area, keyboard,
    // content viewport and loading bar constraints from Blinker Fluid.
    NSMutableArray<NSLayoutConstraint *> *obsolete = [NSMutableArray array];
    for (NSLayoutConstraint *c in stack.constraints) {
        if ((c.firstItem == stack && c.firstAttribute == NSLayoutAttributeHeight &&
             c.secondItem == back && c.secondAttribute == NSLayoutAttributeHeight) ||
            (c.secondItem == stack && c.secondAttribute == NSLayoutAttributeHeight &&
             c.firstItem == back && c.firstAttribute == NSLayoutAttributeHeight)) {
            [obsolete addObject:c];
        }
    }
    if (obsolete.count != 1) return; // unknown app version: leave original UI
    [NSLayoutConstraint deactivateConstraints:obsolete];

    UIButton *tabs = [UIButton buttonWithType:UIButtonTypeSystem];
    [tabs setImage:[UIImage systemImageNamed:@"square.on.square"] forState:UIControlStateNormal];
    [tabs addTarget:controller action:NSSelectorFromString(@"showTabSwitcher")
      forControlEvents:UIControlEventTouchUpInside];
    tabs.accessibilityLabel = @"Tabs";
    for (UIView *v in old) {
        [stack removeArrangedSubview:v];
        [v removeFromSuperview];
    }
    UIStackView *row = [[UIStackView alloc] initWithArrangedSubviews:@[back, forward, reload, tabs, menu]];
    row.axis = UILayoutConstraintAxisHorizontal;
    row.alignment = UIStackViewAlignmentFill;
    row.distribution = UIStackViewDistributionFillEqually;
    row.spacing = 4;
    stack.axis = UILayoutConstraintAxisVertical;
    stack.alignment = UIStackViewAlignmentFill;
    stack.distribution = UIStackViewDistributionFill;
    stack.spacing = 4;
    stack.layoutMarginsRelativeArrangement = YES;
    stack.layoutMargins = UIEdgeInsetsMake(3, 4, 3, 4);
    [stack addArrangedSubview:field];
    [stack addArrangedSubview:row];
    [field.heightAnchor constraintEqualToConstant:43].active = YES;
    [row.heightAnchor constraintEqualToConstant:44].active = YES;
    objc_setAssociatedObject(controller, &tabKey, tabs, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    objc_setAssociatedObject(controller, &installedKey, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    BFApplyChromeStyle(controller);
}

static void DidLoad(id self, SEL cmd) {
    ((void (*)(id, SEL))originalLoad)(self, cmd);
    InstallLayout(self);
}
static void UpdateBackground(id self, SEL cmd) {
    ((void (*)(id, SEL))originalBackground)(self, cmd);
    if (objc_getAssociatedObject(self, &installedKey)) BFApplyChromeStyle(self);
}
static void DarkMode(id self, SEL cmd) {
    ((void (*)(id, SEL))originalDarkMode)(self, cmd);
    if (objc_getAssociatedObject(self, &installedKey)) BFApplyChromeStyle(self);
}

static BOOL Hook(Class cls, SEL sel, IMP replacement, IMP *previous) {
    Method method = class_getInstanceMethod(cls, sel);
    if (!method || method_getNumberOfArguments(method) != 2) return NO;
    char returnType[8] = {0};
    method_getReturnType(method, returnType, sizeof(returnType));
    if (returnType[0] != 'v') return NO;
    *previous = method_getImplementation(method);
    if (!class_addMethod(cls, sel, replacement, method_getTypeEncoding(method))) {
        class_replaceMethod(cls, sel, replacement, method_getTypeEncoding(method));
    }
    return YES;
}

static void TryInstall(void) {
    static BOOL hooked = NO;
    if (hooked) return;
    Class controller = objc_getClass("ContentShellWindowDelegate");
    if (!controller) return;
    if (!Hook(controller, @selector(viewDidLoad), (IMP)DidLoad, &originalLoad)) return;
    Hook(controller, NSSelectorFromString(@"updateBackground"), (IMP)UpdateBackground, &originalBackground);
    Hook(controller, NSSelectorFromString(@"darkModeDidChange"), (IMP)DarkMode, &originalDarkMode);
    hooked = YES;
    // Default to a bottom bar for new preferences, never overwrite saved choice.
    [NSUserDefaults.standardUserDefaults registerDefaults:@{@"BlinkToolbarBottom": @YES}];
    for (UIWindow *window in UIApplication.sharedApplication.windows) {
        UIViewController *vc = window.rootViewController;
        if ([vc isKindOfClass:controller] && vc.isViewLoaded) InstallLayout(vc);
    }
}

@interface BFModernBootstrap : NSObject @end
@implementation BFModernBootstrap
+ (void)load {
    // Loader may run before Chromium's UIKit controller is registered.
    dispatch_async(dispatch_get_main_queue(), ^{
        TryInstall();
        [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidBecomeActiveNotification
           object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
            (void)note;
            TryInstall();
        }];
    });
}
@end
