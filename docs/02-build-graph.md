### 1. Execution model

Build a small, single-binary C++ DAG runner. Ship it as a binary; bootstrap from vendored source with `clang++` on the phone. No Python runtime, Make, Ninja, or CMake required. Reuse the verified Swift compile/link/sign commands as toolchain profiles, not as a second scheduler.

Each action declares argv, inputs, outputs, working directory, and a resource class. Spawn directly, without a shell. Keep per-action records on disk and publish outputs atomically before marking an action successful. Provide `graph`, `explain` (“which input changed?”), and `replay` (exact argv, cwd, and environment).

I would **not** build a Make generator, a package resolver, remote execution, or a Swift incremental compiler. The hard part is dependency discovery, not topological sorting.

### 2. Manifest and graph

JSON; paths are project-relative, `deps` names other targets, and `system` frameworks link but do not embed. `profile` resolves the SDK, target triple, compiler, linker, signer, and tweak staging paths.

```json
{
  "schema": 1,
  "profile": "iphone-arm64-rootless",
  "targets": {
    "Badge": {
      "kind": "tweak",
      "sources": ["Badge/Hook.m"],
      "filter": "Badge/Badge.plist",
      "frameworks": {"system": ["UIKit"]},
      "libraries": ["ellekit"]
    },
    "Desk": {
      "kind": "app",
      "sources": ["Desk/main.swift"],
      "info_plist": "Desk/Info.plist",
      "entitlements": "Desk/Desk.entitlements",
      "frameworks": {
        "system": ["UIKit"],
        "embed": ["Vendor/Charts.framework"]
      },
      "resources": ["Desk/Assets"],
      "deps": ["BridgeKit"]
    },
    "inspect": {
      "kind": "tool",
      "sources": ["Tools/main.cpp"],
      "cxxflags": ["-std=c++20"]
    },
    "BridgeKit": {
      "kind": "static_library",
      "module": "BridgeKit",
      "sources": ["Bridge/Core.swift", "Bridge/Shim.m", "Bridge/Calc.cpp"],
      "include_dirs": ["Bridge/include"],
      "bridging_header": "Bridge/include/Bridge.h",
      "emit_objc_header": true
    }
  }
}
```

- **Tweak:** compile → link dylib → sign → stage `Badge.dylib` and `Badge.plist` under matching basenames in the profile’s injection directory.
- **App:** compile → link → assemble `.app` with Info.plist, executable, resources, and embedded frameworks → sign embedded code first, then the app with its entitlements. Validate `CFBundleExecutable` against the staged executable.
- **Tool:** compile → link → sign one binary.
- **Mixed:** one Swift compile action emits object code, `.swiftmodule`, and `BridgeKit-Swift.h`. ObjC files importing that generated header wait for it. The bridging header sees only independent C/ObjC declarations, never the generated Swift header. Archive Swift/ObjC/C++ objects. Swift clients compile against the module and link against the archive; the final link profile supplies Swift and C++ runtime requirements.

### 3. Incrementality

Hash the effective command (ordered flags and response-file contents), cwd, relevant environment, toolchain identity, and path/content identities of inputs the action can observe. For Clang, that includes source, transitive headers—including SDK headers—forced includes, PCHs, module maps, and imported modules. For Swift, include all sources in the module action, imported Swift modules, and the bridging header’s full Clang dependency closure. Pin the SDK and compiler resources as an immutable, fingerprinted installation rather than rehashing them per action.

Use Clang depfiles with `-MD` and compiler-supported Swift dependency scanning where available. Declare generated inputs before discovery. A previous depfile records successful lookups, not failed ones: a new header earlier on `-I` can shadow the old one. Invalidate discovery on relevant search-directory entry or symlink changes. Where scanning cannot account for implicit modules, conservatively fingerprint the applicable mutable search trees; don’t trust a shared opaque module cache.

Hash link inputs separately: objects, archives, resolved libraries/frameworks, and link flags. Hash plist, resources, entitlements, and signing options only at the stages that consume them. Common stale-build bugs: using `-MMD` with a mutable SDK, tracking only direct imports, keying on mtimes alone, and treating a changed signing input as a no-op because the executable didn’t change.

### 4. Six-core scheduling

Use six worker slots but start with **two concurrent Clang jobs**. Admit more only when measured peak RSS and current headroom permit; budget for compiler subprocesses too. Give Swift and links heavier reservations; start with one heavy job at a time and cap compiler-internal parallelism. On memory pressure, stop admitting work. If a job is killed under pressure, retry it once alone; if that fails, report it rather than looping.

### 5. Three slow spots

1. **Dependency scans and filesystem walks:** share directory snapshots and file digests within a build; fingerprint immutable SDKs once.
2. **Swift module recompiles:** split large modules at stable interfaces; keep one action per module until the driver’s incremental mode is verified.
3. **Relinking, copying, and signing:** invalidate each stage independently, reuse unchanged staged files, and sign only when signing inputs change.