#!/usr/bin/env python3
import subprocess
import re
import os
import sys
import threading
import signal
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('AyatanaAppIndicator3', '0.1')
from gi.repository import Gtk, GLib, AyatanaAppIndicator3
from PIL import Image, ImageDraw, ImageFont

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(SCRIPT_DIR, 'state')
ICON_PATH = os.path.join(STATE_DIR, 'snapper-list.png')


def get_snapshots():
    try:
        result = subprocess.run(
            ['sudo', '-n', 'snapper', 'list', '--columns', 'number,type,date,description'],
            capture_output=True, text=True, timeout=10
        )
        lines = result.stdout.strip().splitlines()
        snapshots = []
        for line in lines:
            line = line.strip()
            if not line or line.startswith('#') or line.startswith('─') or line.startswith('Number'):
                continue
            # Keep empty date/description columns.  Removing empty fields
            # shifts the columns and drops valid snapshots such as post
            # snapshots whose description is blank.
            parts = [p.strip() for p in line.split('│')]
            if len(parts) >= 4:
                num = parts[0].strip().rstrip('*')
                stype = parts[1].strip()
                date = parts[2].strip()
                desc = parts[3].strip()
                snapshots.append((int(num), stype, date, desc))
        snapshots.sort(key=lambda x: x[0], reverse=True)
        build_labels = get_build_labels([snapshot[0] for snapshot in snapshots])
        return [snapshot + (build_labels.get(snapshot[0], ""),) for snapshot in snapshots]
    except Exception as e:
        return [('error', '', '', str(e), '')]


def get_build_labels(snapshot_numbers):
    """Read each snapshot's openSUSE name and VERSION_ID from os-release."""
    if not snapshot_numbers:
        return {}

    script = r'''
for num in "$@"; do
    path="/.snapshots/$num/snapshot/etc/os-release"
    if [ "$num" = 0 ] || [ ! -r "$path" ]; then
        path=/etc/os-release
    fi
    name=$(sed -n 's/^NAME=//p' "$path" | head -n 1 | tr -d '"')
    version=$(sed -n 's/^VERSION_ID=//p' "$path" | head -n 1 | tr -d '"')
    printf '%s\t%s\t%s\n' "$num" "$name" "$version"
done
'''
    try:
        result = subprocess.run(
            ['sudo', '-n', 'bash', '-c', script, 'snapper-list']
            + [str(number) for number in snapshot_numbers],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            return {}
        labels = {}
        for line in result.stdout.splitlines():
            parts = line.split('\t', 2)
            if len(parts) == 3:
                number, name, version = (part.strip() for part in parts)
                if name and version:
                    labels[int(number)] = f"{name} {version}"
        return labels
    except Exception:
        return {}


def build_full_text(snapshots):
    if not snapshots:
        return "No snapshots found"
    lines = []
    for num, stype, date, desc, build_label in snapshots:
        label = f"{num} [{stype}]"
        if build_label:
            label += f" [{build_label}]"
        if date:
            label += f" {date}"
        if desc:
            label += f" - {desc}"
        lines.append(label)
    header = f"Snapper Snapshots ({len(snapshots)} total)"
    return header + "\n" + "\n".join(lines)


def build_summary(snapshots):
    return f"S: {len(snapshots)}"


def make_icon():
    os.makedirs(STATE_DIR, exist_ok=True)
    size = 22
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = None
    for path in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ]:
        try:
            font = ImageFont.truetype(path, 16)
            break
        except (IOError, OSError):
            continue
    if font is None:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), "S", font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = (size - tw) / 2 - bbox[0]
    y = (size - th) / 2 - bbox[1]
    draw.text((x, y), "S", fill=(255, 255, 255, 255), font=font)
    img.save(ICON_PATH)
    return ICON_PATH


class SnapperTray:
    def __init__(self):
        self.indicator = None
        self.info_item = None
        self.summary = ""
        self.full_text = ""
        self._build_ui()
        self._refresh()
        GLib.timeout_add_seconds(300, self._periodic_refresh)

    def _build_ui(self):
        icon_path = make_icon()
        self.indicator = AyatanaAppIndicator3.Indicator.new(
            "snapper-list-tray",
            icon_path,
            AyatanaAppIndicator3.IndicatorCategory.SYSTEM_SERVICES,
        )
        self.indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
        self.indicator.set_title("Snapper")
        self.indicator.set_label("...", "")

        menu = Gtk.Menu()

        self.info_item = Gtk.MenuItem()
        self.info_item.set_sensitive(False)
        self.info_label = Gtk.Label(label="Loading...", xalign=0)
        self.info_label.set_markup('<span foreground="white">Loading...</span>')
        self.info_item.add(self.info_label)
        menu.append(self.info_item)

        menu.append(Gtk.SeparatorMenuItem())

        refresh_item = Gtk.MenuItem(label="Refresh")
        refresh_item.connect("activate", lambda *_: self._refresh())
        menu.append(refresh_item)

        restart_item = Gtk.MenuItem(label="Restart Script")
        restart_item.connect("activate", lambda *_: self._restart())
        menu.append(restart_item)

        quit_item = Gtk.MenuItem(label="Quit Script")
        quit_item.connect("activate", lambda *_: Gtk.main_quit())
        menu.append(quit_item)

        menu.show_all()
        self.indicator.set_menu(menu)

    def _refresh(self):
        def fetch():
            snapshots = get_snapshots()
            full = build_full_text(snapshots)
            summary = build_summary(snapshots)
            GLib.idle_add(self._update_ui, summary, full)
        threading.Thread(target=fetch, daemon=True).start()

    def _update_ui(self, summary, full):
        self.summary = summary
        self.full_text = full
        self.indicator.set_title(full)
        self.indicator.set_label(summary, "")
        escaped = GLib.markup_escape_text(full)
        self.info_label.set_markup(f'<span foreground="white">{escaped}</span>')
        return False

    def _periodic_refresh(self):
        self._refresh()
        return True

    def _restart(self):
        Gtk.main_quit()
        subprocess.Popen([sys.executable] + sys.argv)


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    SnapperTray()
    Gtk.main()


if __name__ == "__main__":
    main()
