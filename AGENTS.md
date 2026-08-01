# snapper-list agent instructions

Scope: only the `snapper-list` Tumble Script repository.

- Keep `run.sh` as the stable entry point for service lifecycle commands.
- Keep the tray implementation compatible with KDE Plasma Wayland and the
  StatusNotifierItem/AppIndicator protocol.
- Keep troubleshooting history in `_troubleshoot-snapper-list.md`; keep this
  file and `README.md` focused on repository guidance and project usage.
- Do not store credentials or machine-specific secrets in this repository.
- Validate shell and Python syntax after source changes, and confirm the user
  service state when changing service behavior.
