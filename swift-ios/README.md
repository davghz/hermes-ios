# swift-ios

Build and sign Swift programs on a jailbroken iPhone, on the device, with no
Mac.

```bash
swift-ios doctor
swift-ios build hello.swift -o hello
./hello
```

## Why this exists

The Procursus `swift-5.7.2` package gives you a compiler, and nothing else you
need. Four separate problems stand between `swiftc` and a binary that runs;
each one was found by testing on an iPhone X (iPhone10,6, A11) running
iOS 15.6.1 under rootless Dopamine.

### 1. The compiler has no iOS standard library

`swiftc` fails with `unable to load standard library for target
'arm64-apple-ios15.0'`. Neither Procursus Swift package ships a single
`.swiftmodule` for iOS:

```bash
$ dpkg -L swift-5.7.2 | grep -c swiftmodule
0
```

The theos SDK does ship them — 68 modules — so the SDK supplies the resource
directory:

```bash
-resource-dir /var/mobile/theos/sdks/iPhoneOS15.6.sdk/usr/lib/swift
```

### 2. The SDK's module map wants a header clang cannot find

```
error: header 'stdarg.h' not found
```

`stdarg.h` lives in clang's resource directory and is not on the search path
the Swift driver constructs. It has to be injected:

```bash
-Xcc -I/var/jb/usr/lib/llvm-14/lib/swift/clang/include
```

### 3. The frontend parses its own argv[0]

Running the binary as `swiftc-5.7.2` fails before it does anything:

```
error: invalid value 'swiftc-5.7' in '--driver-mode='
```

It must be invoked under a name that is exactly `swiftc`, so the tool creates a
symlink and calls through that.

### 4. Unsigned binaries are SIGKILLed before `main()`

This is the one that costs hours, because there is no error message:

```bash
$ ./hello
Killed: 9          # exit 137, no output, no crash report
```

The binary is a valid Mach-O (`platform 2`, iOS, minos 15.0) and correctly
links `/usr/lib/swift/libswiftCore.dylib`. But that library exists only inside
the dyld shared cache, and dyld will not resolve it for a process without
`platform-application`. Signing with plain `ldid -S` is not enough:

```bash
ldid -S hello                              # still SIGKILLed
ldid -S<entitlements.plist> hello          # runs
```

Once signed with entitlements, the same binary prints its output. That single
difference is the whole reason this tool exists.

## Install

```bash
dpkg -i com.davghz.swift-ios_1.0.0_iphoneos-arm64.deb
swift-ios doctor
```

`doctor` compiles, signs and runs a probe, so a green result means the whole
chain works rather than just the compiler being present.

## Commands

| Command | Purpose |
| --- | --- |
| `swift-ios discover` | resolve every toolchain path as JSON; exits nonzero if incomplete |
| `swift-ios doctor` | compile + sign + run a probe; prints each resolved path |
| `swift-ios build a.swift -o out` | compile, link, sign an executable |
| `swift-ios module lib.swift --name M --output-dir out` | emit `.swiftmodule` + `libM.a` |
| `swift-ios sign <path>` | sign an existing binary |
| `swift-ios env` | print the flag set `build` uses |

`build` takes extra compiler flags after the file list:

```bash
swift-ios build main.swift -o app -I ./modules ./modules/M.swiftmodule/libM.a
```

## Layout

```
/var/jb/usr/local/bin/swift-ios        front-end (subcommands)
/var/jb/usr/share/swift-ios/libexec/discover   path resolution only
/var/jb/usr/share/swift-ios/share/entitlements/  named entitlement profiles
```

**Discovery is separated from policy.** `libexec/discover` resolves and
validates paths and prints JSON; it holds no build flags. The front-end holds
the flags and never invents a path. That means a broken install fails in
`discover` with a list of what is missing, instead of producing a confusing
compile error three steps later.

To point at a different SDK or compiler, set `SWIFT_IOS_SDK`,
`SWIFT_IOS_SWIFTC`, `SWIFT_IOS_CLANG`, `SWIFT_IOS_LDID`, or
`SWIFT_IOS_ENTITLEMENTS`.

## Entitlement profiles

| Profile | Use |
| --- | --- |
| `platform-application` | default; lets a Swift binary load the runtime |
| `automation-client` | adds backboard/HID/screen-capture for automation tools |

```bash
swift-ios build tool.swift -o tool --entitlements automation-client
```

## Modules

`swift-ios module` builds a consumable module plus a static archive. Two
details matter and are handled for you:

- The driver names the module file with the **versioned** triple
  (`arm64-apple-ios15.6.swiftmodule`) but imports look for
  `arm64-apple-ios.swiftmodule`. Both names are emitted, or the import fails
  with `could not find module 'M' for target 'arm64-apple-ios'`.
- Library sources must be compiled `-parse-as-library`, or every archive
  member exports `_main` and linking fails with a duplicate symbol.

## Targets: SDK version is not the deployment version

This is the trap that costs a day, so it is stated separately.

`theos` offers SDKs up to `iPhoneOS16.5.sdk`; iOS 16.5 and 15.6 are both
installed here. Compiling against the 16.5 SDK **works**, but what you deploy
at matters:

| SDK | deployment target | result |
| --- | --- | --- |
| 15.6 | 15.6 | compiles, runs |
| 16.5 | **16.5** | compiles, links, then dies at load: `Symbol not found: _$s10Foundation4DateVACycfC` |
| 16.5 | **15.6** | compiles, runs |

Linking against a newer SDK while targeting that newer version bakes in
Foundation symbols the device does not have. `swift-ios` therefore reads the
host OS version and defaults the deployment target to it, while still using
whichever SDK you select for headers and modules. It warns when a requested
target exceeds the host:

```
WARN: deployment target arm64-apple-ios18.0 exceeds host iOS 15.6.1;
      the binary will link but may fail at load
```

```bash
swift-ios discover                                        # host_ios, sdk_version
SWIFT_IOS_SDK=/var/mobile/theos/sdks/iPhoneOS16.5.sdk \
  swift-ios build app.swift -o app
SWIFT_IOS_TARGET=arm64-apple-ios18.0 swift-ios discover   # warns
```

## Limits, stated plainly

- **No SwiftPM.** There is no `swift-build`/`swift-package` on device, so this
  is a compile-and-link driver, not a package manager. Dependencies are passed
  with `-I` and by linking the archive.
- **One target.** `arm64-apple-ios15.6` from the theos SDK. arm64e and other
  deployment targets are not wired up.
- **Swift 5.7.2 only.** The Procursus 5.9.2 package is rejected by this SDK
  (`this SDK is not supported by the compiler`), so 5.7.2 is the working pair.
- **No debugging story.** No lldb on device; `doctor` and exit codes are the
  verification tools.

## Verified

On the device above, all of these were run, not assumed:

```
swift-ios doctor                -> compile+run: OK
2-module build + link + run     -> "module support: from a Swift module"
dpkg -i from the packaged .deb  -> doctor OK again from the installed copy
```
