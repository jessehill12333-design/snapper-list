#!/usr/bin/env python3
import subprocess
import re
import os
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
HELP_PATH = os.path.join(SCRIPT_DIR, 'help.txt')
DETAIL_PATH = os.path.join(STATE_DIR, 'snapshot-details.txt')


def get_snapshots():
    try:
        result = subprocess.run(
            [
                'sudo', '-n', 'snapper', 'list', '--columns',
                'number,read-only,active,default,type,date,cleanup,pre-number,post-number,userdata,description',
            ],
            capture_output=True, text=True, timeout=10
        )
        lines = result.stdout.strip().splitlines()
        snapshots = []
        for line in lines:
            line = line.strip()
            if not line or line.startswith('#') or line.startswith('─') or line.startswith('Number'):
                continue
            # Keep empty columns.  Removing empty fields shifts the columns
            # and drops valid snapshots such as post snapshots whose
            # userdata and description are blank.
            parts = [p.strip() for p in line.split('│')]
            if len(parts) >= 11:
                num = parts[0].strip().rstrip('*')
                snapshots.append((
                    int(num),
                    parts[1].strip(),
                    parts[2].strip(),
                    parts[3].strip(),
                    parts[4].strip(),
                    parts[5].strip(),
                    parts[6].strip(),
                    parts[7].strip(),
                    parts[8].strip(),
                    parts[9].strip(),
                    parts[10].strip(),
                ))
        snapshots.sort(key=lambda x: x[0], reverse=True)
        build_labels = get_build_labels([snapshot[0] for snapshot in snapshots])
        kernel_versions = get_kernel_versions([snapshot[0] for snapshot in snapshots])
        return [
            snapshot + (
                build_labels.get(snapshot[0], ""),
                kernel_versions.get(snapshot[0], ()),
            )
            for snapshot in snapshots
        ]
    except Exception as e:
        return [('error',) + ('',) * 9 + (str(e), '', ())]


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


def get_kernel_versions(snapshot_numbers):
    """Read the bootable kernel versions registered for each snapshot."""
    if not snapshot_numbers:
        return {}

    script = r'''
for entry in /boot/efi/loader/entries/*.conf; do
    [ -r "$entry" ] || continue
    version=$(sed -n 's/^version[[:space:]]*\([0-9][0-9]*\)@\([^[:space:]]*\).*$/\1\t\2/p' "$entry" | head -n 1)
    [ -n "$version" ] && printf '%s\n' "$version"
done
'''
    try:
        result = subprocess.run(
            ['sudo', '-n', 'bash', '-c', script, 'snapper-list'],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            return {}

        requested = set(snapshot_numbers)
        versions = {}
        for line in result.stdout.splitlines():
            parts = line.split('\t', 1)
            if len(parts) != 2:
                continue
            number, version = (part.strip() for part in parts)
            if not version:
                continue
            try:
                number = int(number)
            except ValueError:
                continue
            if number in requested:
                versions.setdefault(number, set()).add(version)

        kernel_versions = {
            number: tuple(sorted(version_set))
            for number, version_set in versions.items()
        }
        # Snapper's #0 represents the current system, while boot entries are
        # tied to concrete snapshot IDs.  Use the running kernel for #0.
        if 0 in requested and 0 not in kernel_versions:
            kernel_versions[0] = (os.uname().release,)
        return kernel_versions
    except Exception:
        return {}


def build_full_text(snapshots):
    if not snapshots:
        return "No snapshots found"
    lines = []
    for (
        num, read_only, active, default, stype, date, cleanup,
        pre_number, post_number, userdata, desc, build_label, kernel_versions,
    ) in snapshots:
        label = f"{num}"
        if kernel_versions:
            label += f" [kernels: {', '.join(kernel_versions)}]"
        label += f" [{stype}]"
        if build_label:
            label += f" [{build_label}]"
        if date:
            label += f" {date}"
        if desc:
            label += f" - {desc}"
        lines.append(label)
    header = f"Snapper Snapshots ({len(snapshots)} total)"
    return header + "\n" + "\n".join(lines)


def build_detail_text(snapshots):
    """Build the Help-style report opened by the Detail menu item."""
    header = [
        "SNAPPER SNAPSHOT DETAILS",
        "========================",
        "",
        "TYPE MEANINGS",
        "single",
        "  A standalone snapshot that is not part of a pre/post transaction pair.",
        "pre",
        "  A snapshot created before a package or system transaction.",
        "post",
        "  A snapshot created after that transaction; its matching pre snapshot is listed below.",
        "zypp(zypper)",
        "  The transaction description used by Zypper, not a snapshot type.",
        "",
        "FIELD MEANINGS",
        "Read-only: yes means the historical snapshot cannot be modified directly.",
        "Active: yes means the snapshot is currently mounted as the root filesystem.",
        "Default: yes means the snapshot is selected as the normal boot default.",
        "The Snapper * marker is represented by Active: yes in this report.",
        "Snapshot 0 is a virtual current-system entry, not a normal stored snapshot.",
        "Cleanup is Snapper's retention policy for that snapshot.",
        "Important: yes protects a snapshot from ordinary cleanup.",
        "Bootable kernels are available boot choices, not kernels running simultaneously.",
        "The build label is the openSUSE system/build stored inside the snapshot.",
        "Date is when Snapper created the snapshot.",
        "",
    ]
    if not snapshots:
        return "\n".join(header + ["No snapshots found", ""])

    sections = []
    for (
        num, read_only, active, default, stype, date, cleanup,
        pre_number, post_number, userdata, desc, build_label, kernel_versions,
    ) in snapshots:
        if num == 'error':
            sections.append(f"Unable to read snapshots: {desc}")
            continue

        kernels = ', '.join(kernel_versions) if kernel_versions else '(none found)'
        userdata_values = {
            item.split('=', 1)[0]: item.split('=', 1)[1]
            for item in userdata.split()
            if '=' in item
        }
        important = userdata_values.get('important', '(not set)')
        sections.append("\n".join([
            f"Snapshot {num}",
            f"  Type: {stype or '(none)'}",
            f"  Read-only: {read_only or '(unknown)'}",
            f"  Active: {active or '(unknown)'}",
            f"  Default: {default or '(unknown)'}",
            f"  Date: {date or '(none)'}",
            f"  Cleanup: {cleanup or '(none)'}",
            f"  Pre snapshot: {pre_number or '(none)'}",
            f"  Post snapshot: {post_number or '(none)'}",
            f"  Important: {important}",
            f"  Userdata: {userdata or '(none)'}",
            f"  Description: {desc or '(none)'}",
            f"  Build label: {build_label or '(unavailable)'}",
            f"  Bootable kernels: {kernels}",
        ]))

    return "\n".join(header + ["\n\n".join(sections), ""])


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
        self.detail_text = "Snapshot details are still loading. Choose Refresh and try again.\n"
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

        help_item = Gtk.MenuItem(label="Help")
        help_item.connect("activate", lambda *_: self._open_help())
        menu.append(help_item)

        detail_item = Gtk.MenuItem(label="Detail")
        detail_item.connect("activate", lambda *_: self._open_detail())
        menu.append(detail_item)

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
            detail = build_detail_text(snapshots)
            summary = build_summary(snapshots)
            GLib.idle_add(self._update_ui, summary, full, detail)
        threading.Thread(target=fetch, daemon=True).start()

    def _update_ui(self, summary, full, detail):
        self.summary = summary
        self.full_text = full
        self.detail_text = detail
        self.indicator.set_title(full)
        self.indicator.set_label(summary, "")
        escaped = GLib.markup_escape_text(full)
        self.info_label.set_markup(f'<span foreground="white">{escaped}</span>')
        return False

    def _periodic_refresh(self):
        self._refresh()
        return True

    def _open_help(self):
        subprocess.Popen(
            ["xdg-open", HELP_PATH],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _open_detail(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(DETAIL_PATH, 'w', encoding='utf-8') as detail_file:
            detail_file.write(self.detail_text)
        subprocess.Popen(
            ["xdg-open", DETAIL_PATH],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _restart(self):
        subprocess.run(
            ['systemctl', '--user', '--no-block', 'restart', 'snapper-list.service'],
            check=False,
            timeout=5,
        )
        Gtk.main_quit()


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    SnapperTray()
    Gtk.main()


if __name__ == "__main__":
    main()
