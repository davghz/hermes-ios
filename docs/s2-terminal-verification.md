**No. PTY + pyte proves that Hermes renders a particular output stream acceptably under pyte at the sizes you supplied. It does not prove that t3rm reports the right size, interprets the stream the same way, or displays the resulting cells correctly.** Zero overflowing rows at 41, 44, 46, 48, 50, and 57 columns is useful, but a bounded emulator grid can hide overflow by wrapping or clipping it.

### 1. What pyte can miss

| Divergence | Bug it can hide |
|---|---|
| **Width reporting** | The harness sets the PTY width directly. t3rm might derive the wrong column count from its viewport, fail to propagate a resize, or report it correctly while Hermes still lays out at 80. |
| **Unicode cell width** | Hermes, pyte, and t3rm can disagree about how many cells CJK characters, combining marks, ambiguous-width characters, or emoji sequences occupy. That can shift the cursor, overwrite text, or wrap early. |
| **Glyph metrics and clipping** | Even when the cell grids agree, the iPhone font or fallback glyph can overhang, clip, or render as a missing-glyph box. pyte does not draw glyphs. |
| **Cursor addressing and terminal modes** | Differences in right-edge autowrap, cursor positioning, erasure, or redraw can leave stale characters or duplicate prompts on t3rm but not in pyte. |
| **Color and attributes** | Grid attributes do not prove that t3rm resolves them to legible colors. Palette mapping, reverse video, or low contrast can make correct text unreadable. |

### 2. Strongest screenshot-free verification

**Use t3rm on the iPhone as the integration test target.** A normal on-device CLI has no supported public API for reading another app’s accessibility tree. If you can ship an instrumented t3rm build, add a test-only in-app probe that exports the actual visible grid feeding the renderer and the `t3rm.terminal` accessibility value separately. If a device automation path can already read that element, use it; don’t assume the identifier grants access. If neither route exists, be explicit: pyte is the strongest available proxy, not device verification.

Export viewport bounds, cell size, rows/columns, visible cells with continuation markers and attributes, cursor position, and soft-wrap flags if available. Also record the PTY size as seen inside the session and the width Hermes actually uses. Assert after a known redraw:

- **Geometry:** expected columns derived from usable viewport and cell metrics = t3rm grid columns = session PTY columns = Hermes layout columns. Repeat after a viewport change; verify the new size reaches Hermes and triggers a redraw.
- **Content:** exactly one active prompt in the expected visible region, not across scrollback. Its text, input, and cursor occupy expected cells. Editing and shortening a line leaves no stale suffix.
- **Wrapping:** for fixtures whose words fit on a row, breaks occur only at expected boundaries. Assert soft-wrap locations and that final tokens remain visible; explicitly allow splits for overlong tokens. Check exact-fit and one-cell-over cases, including wide and combining characters. Merely counting columns in a fixed grid proves nothing.
- **Cross-check:** compare t3rm and pyte cell-by-cell on the same captured stream and size sequence. Use independently specified expected cells for key cases: agreement alone is not correctness. Compare the accessibility value against the expected visible-text projection, without normalizing away meaningful line breaks. Accessibility text alone cannot prove cursor placement, styling, or clipping.

### 3. If screenshots become possible

Capture deterministic frames with fixed font, theme, scale, viewport, and cursor state. Compare the terminal crop to a reviewed baseline for that configuration using a tolerance for antialiasing. Check expected text and cursor bounds against the cell grid, and test right-edge and bottom-row clipping, missing glyphs, and foreground/background contrast. Do not mask the edges where the regression would show up.

### 4. Smoke tests and false confidence

**Run in CI:** PTY fixtures at all six measured widths; exact-fit and overflow-by-one cases; Unicode, cursor editing, redraw/erase, and resize. Require the suite to fail when the old 80-column behavior is reintroduced. If device instrumentation exists, add a narrow-width and resize smoke run against t3rm’s grid and accessibility output.

**Don’t count as proof:** process exit zero, a prompt substring in stdout, stripped ANSI output, an accessibility element that merely exists, or “no row exceeds grid width” measured *after* wrapping or clipping. None verifies correct placement on the phone.