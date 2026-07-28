#!/usr/bin/env bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
service_dir="$HOME/.config/systemd/user"

mkdir -p "$service_dir"
install -m 0644 "$script_dir/snapper-list.service" "$service_dir/snapper-list.service"

systemctl --user daemon-reload
systemctl --user enable --now snapper-list.service
echo "Snapper list tray installed and started."
