#!/bin/bash
# Install the host-side self-healing layer for the FieldStation Live VM.
# Run as the enrolled user on the Acer (astro). Idempotent.
set -Eeuo pipefail
KIT="${DDK_KIT_ID:-253ca89d-cde3-4f21-a7a4-cb341b592d83}"
HERE="$(cd "$(dirname "$0")" && pwd)"
APP_SRC="$HERE/../app"
BASE="$HOME/.local/share/ddk-fieldstation/$KIT"
UNITS="$HOME/.config/systemd/user"
MOUNT=/etc/systemd/system/run-media-astro-Ventoy.mount

[ -d "$BASE/app" ] || { echo "kit not installed: $BASE" >&2; exit 1; }

sed "s/@KIT_ID@/$KIT/g" "$APP_SRC/supervise-live.py" > "$BASE/app/supervise-live.py.tmp"
chmod 700 "$BASE/app/supervise-live.py.tmp"
mv "$BASE/app/supervise-live.py.tmp" "$BASE/app/supervise-live.py"

mkdir -p "$UNITS"
for u in ddk-field-live-autostart.service ddk-field-live-launcher.service; do
  sed "s/@KIT_ID@/$KIT/g" "$HERE/$u" > "$UNITS/$u"
  chmod 644 "$UNITS/$u"
done
sudo install -m 644 -o root -g root "$HERE/run-media-astro-Ventoy.mount" "$MOUNT"

systemctl --user daemon-reload
sudo systemctl daemon-reload
systemctl --user enable ddk-field-live-launcher.service ddk-field-live-autostart.service
sudo systemctl enable run-media-astro-Ventoy.mount
systemctl --user restart ddk-field-live-autostart.service
echo "installed: $(systemctl --user is-enabled ddk-field-live-autostart.service) / $(systemctl --user is-active ddk-field-live-autostart.service)"
