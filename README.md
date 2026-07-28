# snapper-list

Show snapper snapshots in the system tray with a right-click menu to refresh or quit.

## Purpose

A system-tray indicator that lists Btrfs snapshots from `snapper` in the menu, auto-refreshing every 5 minutes. Runs as a systemd user service.

## Dependencies

- `snapper` (with root access)
- `sudo` (NOPASSWD rule for snapper)
- Python 3 with `gi` (GTK 3), `AyatanaAppIndicator3`, and `Pillow`

## Layout

```
snapper-list/
├── install.sh          # Install and enable the systemd user service
├── run.sh              # Start/stop/restart/status/tray/install
├── snapper-list.py     # Tray indicator (AyatanaAppIndicator3)
├── snapper-list.service # systemd user unit
└── README.md
```

## Open issues

_(none)_

## Resolved issues

### make-script skill not loaded at start

**Status:** FIXED 2026-07-27

**Symptom:** Script was scaffolded from memory without following the Tumble Scripts layout rules.

**Root cause:** The make-script skill was not loaded before creating the tool. The agent jumped straight to writing code.

**Fix:** Added explicit note to `make-script/SKILL.md` description: "Always load this skill before doing anything else when the user says `make-script` or asks to create a Tumble Scripts tool. Never scaffold files from memory — read the skill first."

**Verify:** Next `make-script` invocation loads the skill first.

---

### .desktop file placed in subfolder

**Status:** FIXED 2026-07-27

**Symptom:** `.desktop` file was saved to `tumble-shortcut/system/` instead of directly in `tumble-shortcut/`.

**Root cause:** Agent pattern-matched to existing subfolder structure instead of following step 7 of the skill which says `$STORAGE_ROOT/tumble-shortcut/<name>.desktop`.

**Fix:** Moved `.desktop` file to `/tumble-storage/tumble-shortcut/snapper-list-tray.desktop`. Added bold warning to step 7: "Do not place the shortcut in a subfolder of `tumble-shortcut/`."

**Verify:** `ls /tumble-storage/tumble-shortcut/snapper-list-tray.desktop` exists.

---

### Icon 64x64 instead of 22x22

**Status:** FIXED 2026-07-27

**Symptom:** Tray icon was rendered at 64x64 pixels.

**Root cause:** Step 6b specifies 22x22px but agent used 64x64.

**Fix:** Changed icon size to 22x22 in `snapper-list.py`.

**Verify:** `python3 -c "from PIL import Image; print(Image.open('state/snapper-list.png').size)"` returns `(22, 22)`.

---

### Icon saved to temp file instead of state/

**Status:** FIXED 2026-07-27

**Symptom:** Icon was saved to `/tmp/` via `tempfile.mkstemp`.

**Root cause:** Step 6b says to save to `state/<name>.png` (gitignored).

**Fix:** Changed to save icon to `state/snapper-list.png` under the tool directory.

**Verify:** `ls state/snapper-list.png` exists.

---

### Menu missing info item and Restart Script

**Status:** FIXED 2026-07-27

**Symptom:** Right-click menu only had Refresh and Quit.

**Root cause:** Step 6c requires: read-only info item at top, Refresh, Restart Script, Quit Script.

**Fix:** Added all four required menu items. Restart Script calls `Gtk.main_quit()` then relaunches via `subprocess.Popen`.

**Verify:** Right-click menu shows all four items.

---

### Info item text not white

**Status:** FIXED 2026-07-27

**Symptom:** The read-only info item showed default black text.

**Root cause:** Step 6c requires "full status text in white via Pango markup".

**Fix:** Used `Gtk.Label` with `set_markup('<span foreground="white">...</span>')` and `GLib.markup_escape_text()`.

**Verify:** Menu info item text appears white.

---

### Tooltip only showed snapshot count

**Status:** FIXED 2026-07-27

**Symptom:** Hovering over the tray icon only showed "Snapper (17)" instead of the full snapshot list.

**Root cause:** `indicator.set_title()` was set to a count summary instead of the full text.

**Fix:** Changed `set_title(full)` to pass the complete snapshot list as the tooltip.

**Verify:** Hovering shows all snapshots.

---

### Menu info item truncated to 120 chars

**Status:** FIXED 2026-07-27

**Symptom:** The menu info item only showed the first 120 characters of the snapshot list.

**Root cause:** Code truncated with `full[:120]`.

**Fix:** Removed truncation — now shows full snapshot list.

**Verify:** Menu info item displays all snapshots.

### Tray icon not visible on KDE Wayland

**Status:** FIXED 2026-07-27

**Symptom:** The service started but no tray icon appeared in the KDE Plasma system tray.

**Root cause:** The original script used `Gtk.StatusIcon`, which is deprecated and does not work on KDE Wayland sessions.

**Fix:** Rewrote `snapper-list.py` to use `AyatanaAppIndicator3` (StatusNotifierItem), which is the modern tray protocol for KDE Plasma.

**Verify:** The tray icon appears in the KDE system tray after restarting the service.

---

### Parser returns 0 snapshots despite snapper having data

**Status:** FIXED 2026-07-27

**Symptom:** The tray icon shows "No snapshots found" even though `snapper list` returns data.

**Root cause:** `snapper list` output uses `│` (Unicode box-drawing character U+2502) as column separators. The parser split on `\s{2,}` (multiple whitespace), which does not match the `│` separator, so no fields were extracted.

**Fix:** Changed the parser in `snapper-list.py` to split on `│` directly:

```python
parts = [p.strip() for p in line.split('│')]
parts = [p for p in parts if p]
```

Also changed the separator-line filter from `---` to `─` (Unicode horizontal line).

**Verify:** `python3 snapper-list.py` shows the correct snapshot count in the tray title.

---

### snapper list requires root but service runs as user

**Status:** FIXED 2026-07-27

**Symptom:** The tray indicator shows "error" or "No snapshots found" because `snapper list` returns "No permissions" when run as a normal user.

**Root cause:** `snapper list` requires root privileges. The systemd user service runs as the logged-in user.

**Fix:** Updated `snapper-list.py` to call `sudo -n snapper list ...` and created a sudoers rule:

```
/etc/sudoers.d/snapper-list:
jesse ALL=(root) NOPASSWD: /usr/bin/snapper list *, /usr/bin/snapper status *, /usr/bin/snapper list
```

**Verify:** `sudo -n snapper list --columns number` returns snapshot data without a password prompt.

---

### Service not installed

**Status:** FIXED 2026-07-27

**Symptom:** The `.desktop` launcher calls `run.sh start` but the systemd user service does not exist.

**Root cause:** The service file was never copied to `~/.config/systemd/user/` and enabled.

**Fix:** Ran `/tumble-storage/tumble-script/snapper-list/install.sh` which copies the service file and runs `systemctl --user enable --now snapper-list.service`.

**Verify:** `systemctl --user status snapper-list.service` shows `Active: active (running)`.
