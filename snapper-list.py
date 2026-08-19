#!/usr/bin/env python3
import subprocess
import re
import os
import sys
import json
import threading
import signal
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "xcb"

from PySide6 import QtCore, QtGui, QtSvg, QtWidgets

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(SCRIPT_DIR, 'state')
ICON_SVG_PATH = os.path.join(SCRIPT_DIR, 'desktop', 'snapper-list.svg')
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
    header = f"Snapper ({len(snapshots)})"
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
    return f"Snapper ({len(snapshots)})"


def _load_icon_svg():
    """Return the icon SVG text. Source of truth is desktop/snapper-list.svg,
    so the tray and the Dolphin thumbnail always render the same pixels."""
    try:
        with open(ICON_SVG_PATH, 'r', encoding='utf-8') as svg_file:
            return svg_file.read()
    except (OSError, IOError):
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
            '<rect x="0" y="0" width="64" height="64" rx="12" fill="#6d28d9"/>'
            '<text x="32" y="48" font-family="DejaVu Sans" font-size="46" '
            'font-weight="bold" fill="#ffffff" text-anchor="middle">S</text>'
            '</svg>'
        )


def svg_to_icon(svg_text, size=64):
    """Render SVG to a QPixmap and return a QIcon. Done in-process via Qt's
    QSvgRenderer, exactly like opencode-go-cost, so Plasma's on-disk icon
    cache can never go stale on us."""
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(svg_text.encode("utf-8")))
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QtGui.QIcon(pixmap)


_ICON_CACHE = {"svg": None, "icon": None}


def get_icon():
    cached_svg = _ICON_CACHE["svg"]
    current_svg = _load_icon_svg()
    if cached_svg != current_svg or _ICON_CACHE["icon"] is None:
        _ICON_CACHE["svg"] = current_svg
        _ICON_CACHE["icon"] = svg_to_icon(current_svg)
    return _ICON_CACHE["icon"]


PLASMA_TRAY_GEOMETRY_SCRIPT = """
var out = [];
var ps = panels();
for (var i = 0; i < ps.length; ++i) {
    var p = ps[i];
    var sg = screenGeometry(p.screen);
    var ws = p.widgets();
    for (var j = 0; j < ws.length; ++j) {
        var w = ws[j];
        if (w.type === "org.kde.plasma.systemtray") {
            out.push({
                x: sg.x + w.geometry.x,
                y: sg.y + sg.height - p.height + w.geometry.y,
                width: w.geometry.width,
                height: w.geometry.height
            });
        }
    }
}
print(JSON.stringify(out));
"""


def _plasma_tray_rects():
    try:
        result = subprocess.run(
            [
                "qdbus6",
                "org.kde.plasmashell",
                "/PlasmaShell",
                "org.kde.PlasmaShell.evaluateScript",
                PLASMA_TRAY_GEOMETRY_SCRIPT,
            ],
            capture_output=True,
            text=True,
            timeout=1,
            check=False,
        )
        return [
            QtCore.QRect(
                int(item["x"]),
                int(item["y"]),
                int(item["width"]),
                int(item["height"]),
            )
            for item in json.loads(result.stdout.strip())
        ]
    except (OSError, TypeError, ValueError, json.JSONDecodeError, subprocess.SubprocessError):
        return []


def _tray_anchor(tray_geometry):
    rects = _plasma_tray_rects()
    primary_screen = QtGui.QGuiApplication.primaryScreen()
    if primary_screen:
        primary_rects = [
            rect for rect in rects if primary_screen.geometry().intersects(rect)
        ]
        if primary_rects:
            return max(primary_rects, key=lambda rect: rect.center().x()).center()
    if rects:
        return max(rects, key=lambda rect: rect.center().x()).center()
    if primary_screen:
        geometry = primary_screen.geometry()
        return QtCore.QPoint(geometry.center().x(), geometry.bottom() - 24)
    if tray_geometry.isValid() and not tray_geometry.isEmpty():
        return tray_geometry.center()
    return QtGui.QCursor.pos()


class TrayTooltipPopup(QtWidgets.QLabel):
    """Tooltip-styled detail window for left-click."""

    def __init__(self, app):
        flags = (
            QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
        )
        super().__init__(None, flags)
        self.app = app
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        font.setPointSizeF(font.pointSizeF() * 1.3)
        self.setFont(font)
        self.setMargin(8)
        self.setWordWrap(False)
        self.setStyleSheet(
            "QLabel { color: palette(toolTipText); "
            "background: palette(toolTipBase); border: 1px solid palette(mid); "
            "border-radius: 4px; padding: 4px; }"
        )
        self.dismiss_timer = QtCore.QTimer(self)
        self.dismiss_timer.setInterval(100)
        self.dismiss_timer.setSingleShot(True)
        self.dismiss_timer.timeout.connect(self._dismiss_if_inactive)

    def show_text(self, text, anchor):
        screen = QtGui.QGuiApplication.screenAt(anchor) or QtGui.QGuiApplication.primaryScreen()
        available = screen.availableGeometry()
        max_width = max(320, available.width() - 24)
        max_height = max(120, available.height() - 24)

        self.setMinimumSize(0, 0)
        self.setMaximumSize(QtCore.QSize(16777215, 16777215))
        self.setWordWrap(False)
        self.setText(text)
        self.adjustSize()
        if self.width() > max_width:
            self.setWordWrap(True)
            self.setFixedWidth(max_width)
            self.adjustSize()
        if self.height() > max_height:
            self.setFixedHeight(max_height)

        x = anchor.x() - self.width() // 2
        above_y = anchor.y() - self.height() - 8
        below_y = anchor.y() + 10
        y = above_y if above_y >= available.top() else below_y
        x = max(available.left(), min(x, available.right() - self.width() + 1))
        y = max(available.top(), min(y, available.bottom() - self.height() + 1))
        self.move(x, y)
        self.show()
        self.move(x, y)
        self.raise_()
        self.activateWindow()
        self.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
        self.app.removeEventFilter(self)
        self.app.installEventFilter(self)
        self.dismiss_timer.start(500)

    def hide_popup(self):
        self.dismiss_timer.stop()
        self.app.removeEventFilter(self)
        self.hide()

    def _dismiss_if_inactive(self):
        if not self.isVisible():
            return
        if QtGui.QGuiApplication.focusWindow() is not self:
            self.hide_popup()
        elif self.isVisible():
            self.dismiss_timer.start()

    def eventFilter(self, watched, event):
        if self.isVisible():
            if event.type() == QtCore.QEvent.Type.KeyPress and event.key() == QtCore.Qt.Key.Key_Escape:
                self.hide_popup()
                return True
            if event.type() == QtCore.QEvent.Type.MouseButtonPress:
                self.hide_popup()
            elif event.type() in (
                QtCore.QEvent.Type.ApplicationDeactivate,
                QtCore.QEvent.Type.WindowDeactivate,
            ):
                self.hide_popup()
        return super().eventFilter(watched, event)

    def closeEvent(self, event):
        self.app.removeEventFilter(self)
        super().closeEvent(event)


class SnapperTray(QtCore.QObject):
    update_ready = QtCore.Signal(object)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.refresh_in_flight = False
        self.summary = "Snapper (...)"
        self.full_text = "Snapshot list is still loading."
        self.detail_text = "Snapshot details are still loading. Choose Refresh and try again.\n"

        self.tray = QtWidgets.QSystemTrayIcon(app)
        self.tray.setIcon(get_icon())
        self.tray.setToolTip("")
        self.tooltip_popup = TrayTooltipPopup(app)

        self.menu = QtWidgets.QMenu()
        self.status_action = self.menu.addAction("Loading...")
        self.status_action.setEnabled(False)
        self.menu.addSeparator()
        self.menu.addAction("Refresh", self.refresh)
        self.menu.addAction("Help", self._open_help)
        self.menu.addAction("Detail", self._open_detail)
        self.menu.addSeparator()
        self.menu.addAction("Restart Script", self._restart)
        self.menu.addAction("Quit Script", self.app.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_activated)

        # Show only after the icon and initial native tooltip are ready. Plasma
        # then registers this as a StatusNotifierItem instead of an XEmbed/X11
        # window, so panel hover and the tooltip both work on KDE Wayland.
        self.tray.show()

        self.update_ready.connect(
            self._apply_update, QtCore.Qt.ConnectionType.QueuedConnection
        )
        self.timer = QtCore.QTimer(app)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(300_000)
        self.refresh()

    def refresh(self):
        if self.refresh_in_flight:
            return True
        self.refresh_in_flight = True

        def task():
            try:
                snapshots = get_snapshots()
                full = build_full_text(snapshots)
                detail = build_detail_text(snapshots)
                summary = build_summary(snapshots)
                self.update_ready.emit({"summary": summary, "full": full, "detail": detail})
            except Exception as error:
                self.update_ready.emit({
                    "summary": "Snapper (error)",
                    "full": f"Unable to read snapshots:\n{error}",
                    "detail": f"Unable to read snapshots:\n{error}\n",
                })

        threading.Thread(target=task, daemon=True).start()
        return True

    @QtCore.Slot(object)
    def _apply_update(self, update):
        self.refresh_in_flight = False
        self.summary = update["summary"]
        self.full_text = update["full"]
        self.detail_text = update["detail"]
        self.tray.setIcon(get_icon())
        self.tray.setToolTip("")
        self.status_action.setText(self.summary)

    def _on_activated(self, reason):
        if reason == QtWidgets.QSystemTrayIcon.ActivationReason.Trigger:
            self.tooltip_popup.show_text(
                self.full_text, _tray_anchor(self.tray.geometry())
            )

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
        self.tray.hide()
        self.app.processEvents()
        subprocess.run(
            ['systemctl', '--user', '--no-block', 'restart', 'snapper-list.service'],
            check=False,
            timeout=5,
        )
        self.app.quit()


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("snapper-list")
    app.setQuitOnLastWindowClosed(False)
    if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
        print("System tray is not available in this session.", file=sys.stderr)
        return 1
    app.snapper_tray = SnapperTray(app)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
