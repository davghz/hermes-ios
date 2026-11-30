**Keep three versions separate:** host iOS (15.6), deployment minimum, and SDK version. The working Swift 5.7.2 / iPhoneOS15.6.sdk chain is a baseline, not evidence that the same compiler and linker can consume an 18.x SDK.

### 1. SDK acquisition

- **Xcode export is the primary path.** On a Mac with the required Xcode selected, run `xcrun --sdk iphoneos --show-sdk-path`. Archive that SDK preserving its directory structure and symlinks; transfer it to the phone. Keep `SDKSettings.json` or `.plist`, `usr/include`, `usr/lib/*.tbd`, framework headers, module maps, stubs, and Swift interfaces. The phone can import and use this archive without a Mac at build time. Xcode’s macOS compiler binaries do not run on the phone; provision iOS-hosted tools separately.
- **IPSW is a runtime source, not an SDK source.** Use `BuildManifest.plist` to select the device build identity and locate the OS image and, where applicable, OS cryptex payloads. Extract and open the DMG/APFS images; locate the dyld shared cache and all companion subcaches, typically under `System/Library/Caches/com.apple.dyld` in the system or OS cryptex filesystem. Read cache image metadata and exports to inventory install names, symbols, and re-exports. ZIP extraction and cache parsing can run on-device with suitable tools; image access depends on format, encryption, and privileges. Use a host for image formats the phone cannot open. Even successful extraction does not recover public headers, module maps, availability annotations, or Swift SDK interfaces.
- **A minimal SDK works for a declared API subset.** Prefer a pruned Xcode export. If constructing one, supply vetted declarations, module maps, and `.tbd` stubs with correct install names, platform/architecture entries, exports, weak symbols, and re-exports. Retain transitive dependencies, including `libSystem`. Cache exports alone do not establish that an API is public or how it is declared.
- **Validate on import.** Verify the archive against a trusted digest, reject escaping symlinks, check SDK metadata/platform, then run compile/link probes for each supported toolchain/SDK/arch tuple. Probe Swift imports separately from C. Store results keyed by SDK digest and toolchain build IDs.

### 2. Target contract

Example: `{arch: arm64e, min: "15.0", sdk: "iphoneos18.0", platform: "ios"}`.

- Compile with `-target arm64e-apple-ios15.0 -isysroot <sdk>` for Clang; use `-target` and `-sdk <sdk>` for Swift. `arm64` substitutes directly; neither triple denotes a simulator.
- The direct linker equivalent is `-arch arm64e -syslibroot <sdk> -platform_version ios 15.0 18.0`. Prefer driver linking and verify its effective arguments rather than injecting a second `-platform_version`. Inspect the output: `LC_BUILD_VERSION` should record platform iOS (`2`), `minos=15.0`, and `sdk=18.0`.
- Architecture is in the Mach-O header, not `LC_BUILD_VERSION`. Check `CPU_SUBTYPE_ARM64E` and its ABI/version bits; do not relabel an arm64 binary. Probe the linker’s authenticated relocations and chained fixups. Some toolchains need `-Xlinker -fix_chain_casts`; enable it per tested linker/target, not globally. Inspect the resulting fixup format and test loading on representative target hardware. Successful linking does not establish signing, loader, or arm64e ABI compatibility.

### 3. Fail before the project link

An older SDK can build binaries that run on iOS 17/18 using APIs it already describes. It cannot supply newer declarations, Swift modules, framework stubs, or symbols. Raising `min` does not add them. Conversely, a newer SDK may expose Clang syntax, Swift interfaces, or `.tbd` formats that older tools cannot read.

Reject `min > sdk.version` as an explicit tool policy. Before building, check declared framework/API requirements against SDK inventories and probe imports, stub parsing, and a small link with the exact target flags. Report failures by layer: `SDK_TOO_OLD`, `SDK_API_MISSING`, `SWIFT_INTERFACE_UNSUPPORTED`, `TBD_FORMAT_UNSUPPORTED`, or `ARM64E_FIXUPS_UNSUPPORTED`. Include the failing module/symbol and selected versions. For newer APIs with a lower deployment minimum, enforce availability checks and verify weak linkage where required.

### 4. Layout and manifest schema

```text
$ROOT/
  sdks/iphoneos18.0/<digest>/iPhoneOS.sdk/
  toolchains/<id>/{bin,lib}/
  targets/<id>.json
  cache/probes/<toolchain-id>/<sdk-digest>/<target-id>.json
```

Each manifest binds one toolchain to one target; capability booleans record successful probes, not inferred support.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "additionalProperties": false,
  "required": ["arch","min","sdk","platform","toolchain","caps"],
  "properties": {
    "arch": {"enum":["arm64","arm64e"]},
    "min": {"$ref":"#/$defs/version"},
    "platform": {"const":"ios"},
    "toolchain": {"type":"string","minLength":1},
    "sdk": {
      "type":"object",
      "required":["version","sha256"],
      "additionalProperties":false,
      "properties":{
        "version":{"$ref":"#/$defs/version"},
        "sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"}
      }
    },
    "caps": {
      "type":"object",
      "required":["cLink","swiftLink","fixups"],
      "additionalProperties":false,
      "properties":{
        "cLink":{"type":"boolean"},
        "swiftLink":{"type":"boolean"},
        "fixups":{"enum":["unsupported","legacy","chained","chained-fix-chain-casts"]}
      }
    }
  },
  "$defs":{"version":{"type":"string","pattern":"^[0-9]+\\.[0-9]+(\\.[0-9]+)?$"}}
}
```