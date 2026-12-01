**For an on-device shell, I’d use a SpringBoard tweak that calls the native screenshot path and returns PNG over a root-only Unix socket.** I would not spend time adding entitlements to the CLI until I’d checked the render-call ABI.

### 1. Why the surface is black

There are two distinct failures. The CLI’s `IOSurfaceCreate` sandbox denial explains why that process cannot allocate its own destination; it does not explain why a render into an already allocated surface is black. Trust-cache admission does not grant sandbox permissions, and `ldid -e` shows embedded entitlements, not that a receiving service authorizes the caller.

- **First suspect: wrong private ABI or display selector.** Known iOS callers have used `CARenderServerRenderDisplay(port, CFSTR("LCD"), surface, x, y)`. That is not the four-argument call with numeric `0` in your test. I can’t confirm that signature for 15.6.1 from the return value. Check a native call site in the device’s arm64 shared cache: does `x1` hold a `CFStringRef` or an integer, and does the caller set `x4`? Also check whether the caller consumes `w0` as a status at all.
- **Second suspect: caller authorization or render context.** A returned Mach port does not prove the render server accepted the capture. For allocation, inspect the sandbox denial for the CLI PID: if it says `iokit-open` on `IOSurfaceRootUserClient`, that is the policy check to fix, not bootstrap lookup. For rendering, compare the verified call in SpringBoard and the CLI using equivalent valid surfaces, an unlocked Home Screen, and a recognizable prefill. Read back after the native path’s completion point, honoring the surface stride. If only SpringBoard works, you’ve isolated a caller/context difference. To call it an *entitlement check*, you still need a server log or the receiver’s audit-token authorization branch; the A/B test alone does not identify the gate.

### 2. Routes, ranked for a shell on the phone

| Rank | Route | Likelihood and effort |
|---|---|---|
| 1 | **(b) SpringBoard tweak** | Best bet, moderate effort. Trace the native hardware screenshot with Side + Volume Up, then reuse the image-producing call in the `SBScreenshotManager` path. Use the selector and signature on this build rather than guessing them. |
| 2 | **(a) launchd daemon** | Possible, more diagnostic work. Use the verified `CARenderServerRenderDisplay` ABI and an IOSurface the daemon can allocate or import. First demonstrate that its actual launch context permits the required IOSurface operation and that the render server accepts it. Launching as root with the listed entitlements establishes neither. |
| 3 | **(d) Existing service** | Cheapest if a **host** is acceptable: try `idevicescreenshot`, which uses lockdown’s `com.apple.mobile.screenshotr` on supported setups with a paired host and the matching developer image mounted. That is not a ready-made local shell endpoint. |
| 4 | **(c) SpringBoard XPC** | I don’t know a verified iOS 15.6.1 SpringBoard XPC request that returns screenshot pixels. The existence of `SBScreenshotManager` inside SpringBoard does not imply an exported method. Triggering a saved screenshot is also different from receiving its bytes. |

### 3. Minimal tweak and wire protocol

Filter the tweak to `com.apple.springboard`. Start a Unix socket listener after SpringBoard initialization. **The listener needs no screenshot hook** if it can invoke the verified image-producing method directly. If the native path is asynchronous and only hands off the image through a callback, hook that handoff and complete the pending request there. Run UI work on the main queue as required; encode and write off it. Loading the newly installed tweak requires a **respring**.

Use a private directory writable by SpringBoard, socket mode `0600`, and `getpeereid()` to require peer UID 0. One request per connection: client sends `CAPTURE 1\n`; server replies `OK <byte-count>\n` followed by exactly that many PNG bytes, or `ERR <code>\n`. The shell client writes only the PNG payload to stdout.

### 4. First experiment

**Inspect one native arm64 render call site before changing launch contexts or respringing.** Check `x1`, `x4`, and whether the return value is used. If your prototype or display selector is wrong, fix it and rerun the same capture before investigating authorization. If it matches, the next useful test is the SpringBoard/CLI A/B—not another trust-cache entry.