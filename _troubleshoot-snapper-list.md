# snapper-list — troubleshooting log

This file contains the troubleshooting history for snapper-list.

## Open issues

_(none)_

## Resolved issues

### Tray icon color washed out and S not centered; Plasma icon cache went stale after edits

**Status:** FIXED 2026-08-19

**Shortcut:** /OS-keep/tumble-shortcut/system/snapper-list.desktop

**Symptom:** In the taskbar tray the purple background was nearly invisible (washed to grey) and the white S sat in the upper half, hitting the top of the box. After editing the SVG, Dolphin's thumbnail updated but the tray kept showing the old color/position, so the tray and the Dolphin thumbnail differed.

**Root cause:** The tray used Ayatana `AppIndicator3.Indicator` with a bare PNG file path (`state/snapper-list.png`). Plasma's AppIndicator/SNI host treats raw-path icons as status/symbolic icons and applies the panel's monochrome color-scheme treatment, washing the purple out. It also caches the rendered pixmap on disk (`~/.cache/ksvg-elements`, `~/.cache/icon-cache.kcache`), so edits to the source SVG did not reach the tray until the cache was cleared. The S centering failed because SVG text vertical centering attributes (`dominant-baseline="central"`, `dy="0.35em"`) are not honored consistently by Qt's `QSvgRenderer` (the renderer Plasma and Dolphin use); each renderer placed the baseline differently, leaving the glyph in the upper half.

**Fix:** Ported the tray layer in `snapper-list.py` from GTK/AppIndicator to PySide6 `QSystemTrayIcon`, mirroring the proven `opencode-go-cost` pattern. The icon is now rendered in-process via `QSvgRenderer` -> `QPixmap` -> `QIcon` from the canonical `desktop/snapper-list.svg` (the same file Dolphin thumbnails), so Plasma's on-disk icon cache is never touched and staleness is impossible. The S is converted to an SVG `<path>` extracted from DejaVu Sans Bold and mathematically centered in the 64x64 viewBox, so every renderer places it identically (verified with Qt's `QSvgRenderer`: white bbox y[9-54], vertical center 31.5, 9px margin top and bottom). Background is deep purple `#6d28d9` (non-bright); the old pale lavender stroke `#e9d5ff` that read as pink at 22px was removed. The tooltip title now shows `Snapper (N)` and left-click opens an app-owned status popup with the full snapshot list. Removed the now-unused `state/snapper-list.png` generation and the redundant named-icon install at `~/.local/share/icons/hicolor/scalable/apps/snapper-list.svg`. Snapshot-parsing logic (`get_snapshots`, `build_full_text`, `build_detail_text`) is unchanged.

**Verify:** `systemctl --user is-active snapper-list.service` -> active; no Python errors in journal; tray and Dolphin thumbnail now read the same SVG and match.
