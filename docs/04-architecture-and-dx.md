## 1. Should it exist?

**Against.** Theos already owns the expensive part: years of compatibility fixes for SDKs, Makefiles, Logos, packaging, and jailbreak environments. A replacement inherits that support burden before it earns a single migration. The new Swift path proves you can build and sign on-device; it does not prove anyone needs a new build system. If the result is a nicer manifest and the same “package installed, nothing happened” debugging experience, stop.

**For.** An iOS 15+ tool can make a narrower promise Theos does not make by default: on one device, discover what’s usable, explain what’s missing, build a Swift tweak, and verify that this exact build loaded in the intended process. `swift-ios` already separates discovery from policy, so there’s a useful foundation. The differentiator is a verifiable edit–build–load loop, not Swift syntax or a new package format.

**Verdict: build the narrow tool, not a Theos replacement.** Earn the right to replace anything by making one supported on-device workflow measurably faster and easier to diagnose. If that advantage doesn’t materialize, ship the verification tooling and stop.

## 2. Architecture and CLI

**Core owns contracts and orchestration:**

- **Project model:** versioned manifest for targets, sources, deployment target, dependencies, and host filters. Explicit precedence: CLI overrides manifest, which overrides defaults. No executable manifest.
- **Resolution:** `swift-ios` discovers toolchains and SDKs; policy selects among them or rejects them with a reason. Record selected inputs and identities in the build receipt. A discovered SDK is not necessarily a usable SDK.
- **Build:** turn the resolved project into a build plan; delegate Swift build and module work to `swift-ios`. Cache on resolved inputs, not paths alone. Emit an artifact and receipt with build ID, architecture, deployment target, and toolchain identity.
- **Deployment and verification:** define the artifact, install, probe, and rollback contracts. Ship one first-party reference adapter. Keep environment-specific signing, package layout, installation, relaunch, and crash collection in adapters, not scattered through the core.

An adapter is a versioned interface, not a plugin marketplace. Keep the first adapter in-tree. Don’t expose compiler hooks or invent a plugin for every SDK.

```text
tweak doctor  [--sdk PATH] [--json]
tweak build   [--sdk PATH] [--release]
tweak package [--adapter NAME]
tweak test    --host BUNDLE_ID [--adapter NAME] [--timeout SECONDS] [--json]
```

`build` never installs or relaunches anything. `package` applies the selected adapter’s signing and layout rules without installing. `test` runs the whole loop and names the stage that failed. Don’t duplicate `swift-ios`’s low-level `module` and `sign` commands.

## 3. Coexistence with Theos

**Reuse installed Theos SDKs first.** Discover them read-only, validate them, and offer `--sdk` to override. No second SDK download, no mutation of `$THEOS`, and no claim that every SDK found there is compatible. For existing projects, let `tweak test` consume a Theos-built package through an artifact-input option once that path is supported; users keep their Makefiles and add only the test probe.

Recognize conventional source, filter, and package metadata layouts if it saves typing. Don’t interpret arbitrary Makefiles or promise lossless import. Being a Theos backend is attractive only if a thin recipe can call the new tool for a clearly bounded job. Replacing Theos’s build internals is the most work for the least user benefit.

## 4. On-device testing, no Mac

Start with an already configured device and a disposable user app, not SpringBoard. Install the package, confirm the old host exited, and relaunch. An opt-in probe in the tweak emits a build ID, fresh run token, host identity, and PID at entry, then emits `ready` after initialization. The runner checks both events against this launch. A package-manager success, a live PID, or an old log line is not a pass. `ready` proves initialization, not that the feature works; add a host-level assertion for that.

Capture process exit separately from probe output. When accessible, save the `.ips` crash report, match it to the launch, and retain binary UUIDs and symbols for offline symbolication. If there’s no report, say “host exited; crash report unavailable,” not “tweak crashed.” On failure, stop relaunching and offer rollback to the last known-good package.

The fast path is one `tweak test`: incremental build, install only if the artifact changed, restart only the test host, wait briefly for `ready`. Report timings per stage before trying to optimize them.

## 5. Three phases

1. **Build on-device.** Done when a documented iOS 15+ reference setup can discover an existing Theos SDK, build the Swift fixture cold and incrementally, and diagnose an incompatible SDK without a Mac.
2. **Verify on-device.** Done when a single command reliably distinguishes a matching ready probe, a stale or missing probe, and a controlled post-load crash. Demonstrate rollback and explicitly test the no-crash-report case.
3. **Adopt without migrating.** Done when an existing Theos fixture keeps its Makefile, adds the probe, and passes the same verifier using its own package. Compare repeated edit-to-verified-load runs against the existing workflow. If the tool is neither faster nor materially better at diagnosing failures, don’t expand platform support.