## 1. Why `platform-application` changes the result

The experiment establishes that the **signing change** made the binary runnable, not that Swift requires `platform-application`. Exit 137 is consistent with SIGKILL; it does not identify who sent it or why.

The kernel and AMFI evaluate the executable’s signature and trust at launch, and the kernel can enforce signed-page integrity as code is mapped or faulted in. Dyld resolves dependencies and applies fixups; mapping a non-cache dylib can also encounter library validation. `platform-application` is not proof that the kernel set `CS_PLATFORM_BINARY`, nor does it universally disable library validation. A jailbreak’s policy may treat the entitlement specially. The presence of `libswiftCore.dylib` in the shared cache does not, by itself, explain an entitlement requirement.

**Test:** Keep the executable code, path, OS build, and launcher fixed. Sign once with no entitlements and once with only `platform-application`. Register **both** resulting CDHashes under equivalent trust policy, since changing entitlements changes the signed identity. Repeat without added trust where practicable. Capture AMFI/kernel logs, dyld errors, and termination reports; compare `CS_PLATFORM_BINARY` and `CS_REQUIRE_LV` where observable. Run matched C and Swift probes. Attribute the kill to a particular check only if the evidence identifies it.

## 2. Entitlement profiles

Declare one named profile per target, e.g. `targets.capture.entitlement_profile = "automation"`. Profiles can `extend` one base and add typed capability fragments. Merge identical values; reject conflicting values unless the target explicitly overrides them. Don’t silently union arrays. Emit the resolved plist and the provenance of each key. Keep **trust registration**, **launch context**, and **entitlements** separate.

| Profile | Default and capability requirements |
|---|---|
| `tool` | Empty entitlements. An ordinary CLI has no inherent platform entitlement requirement. |
| `springboard-tweak` | Empty entitlements on the dylib. Loading and runtime privileges depend on SpringBoard and the injection backend. A dylib’s entitlement blob does not grant new rights to its host process. |
| `app` | For a provisioned app, derive `application-identifier` and `com.apple.developer.team-identifier` from the signing identity and provisioning profile. Add `keychain-access-groups` only as needed and authorized. Jailbreak-installed apps need a separate install backend; fabricated team values do not create provisioning or a container. |
| `automation` | Add `com.apple.QuartzCore.global-capture = true` for a QuartzCore global-capture backend and `com.apple.private.hid.client.event-dispatch = true` for an IOHID event-dispatch backend, **where verified**. These are private, backend-specific gates, not a sufficient cross-version entitlement set. Test service authorization, sandbox access, and whether capture returns frames and dispatch delivers events. If a helper performs the operation, test and configure that helper’s identity. |

Do not inherit `platform-application` by default. Make it an explicit override tied to a tested deployment policy.

## 3. iOS 15 versus 16–18

Trust caches and chained fixups are not a new signing system introduced in iOS 16. Use the same signing pipeline on all four releases, with a compatibility matrix keyed by OS build, device architecture, and jailbreak backend.

- **Chained fixups:** The linker emits `LC_DYLD_CHAINED_FIXUPS`; the signer preserves and validates it. Check that the target dyld supports the emitted formats. Finalize load commands, rpaths, and link-edit layout before signing. Re-sign after changing signed bytes. Signing cannot repair malformed fixups.
- **arm64e:** Validate the slice, ABI, and authenticated-pointer fixups against the target OS and, for a dylib, the actual host process. An `arm64e` label alone does not establish compatibility. Signing cannot translate an ABI or repair pointer authentication.
- **Library validation:** Check host policy separately from hash trust. A trusted dylib is not necessarily loadable into a host enforcing team or platform restrictions. Verify the jailbreak backend’s behavior in the intended host.
- **Trust cache:** Register final CodeDirectory hashes for non-cache executables and dylibs **that need added trust under the active policy**. Don’t register resources, the bundle directory, or shared-cache images. Use the hash for the slice and CodeDirectory the device selects. `jbctl trustcache add` takes 40 hex characters here: a 20-byte CDHash, not necessarily SHA-1 and never a whole-file hash.

## 4. Checks and failure reporting

**Before signing:** Check slice/ABI, deployment target, fixups, dependencies and rpaths against the target filesystem **and shared cache**, and resolved entitlements against provisioning where applicable. Sign nested code inside-out. For ldid 2.1.5 use `ldid -S<file.xml>`.

**After signing:** Reparse the installed bytes. Verify signature layout, page and special-slot hashes, and entitlement encoding and XML/DER agreement where applicable. Print per-slice CDHashes and trust-registration results. Separate offline verification from on-device acceptance.

**On failure**, print the stage, OS build, launcher or host, selected slice, CDHash, profile, and strongest available evidence:

- **SIGKILL:** Report the observed signal and any termination namespace/reason. Distinguish code signing, jetsam, and external kills; otherwise print `cause undetermined`.
- **Launch crash:** Report the exact dyld error and dependency chain, or the exception and first symbolicated frames. Don’t label every pre-main crash a signing failure.
- **`codesign` invalid:** Print the exact verifier error, failing slice or nested path, and whether it concerns integrity, bundle sealing, or a signing requirement. Do not treat that result alone as a verdict on jailbreak trust.