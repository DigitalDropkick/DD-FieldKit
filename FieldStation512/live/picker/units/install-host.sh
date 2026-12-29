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
DRIVE=/run/media/astro/Ventoy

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

# Saved-kit libvirt pools: point them at the Ventoy drive and stop them autostarting
# before the drive is mounted (libvirtd logged "cannot open directory
# /mnt/fieldstation/..." on every boot). They are not used by the live VM path.
if command -v virsh >/dev/null 2>&1; then
  V="virsh -c qemu:///session"
  for spec in "Linux:$DRIVE/ISO" "VM:$DRIVE/VM"; do
    n="${spec%%:*}"; p="${spec#*:}"
    if $V pool-info "$n" >/dev/null 2>&1; then
      cur=$($V pool-dumpxml "$n" 2>/dev/null | sed -n 's:.*<path>\(.*\)</path>.*:\1:p' | head -1)
      if [ "$cur" != "$p" ]; then
        t=$(mktemp); $V pool-dumpxml "$n" > "$t"
        sed -i "s:<path>.*</path>:<path>$p</path>:" "$t"
        $V pool-define "$t" >/dev/null; rm -f "$t"
      fi
      $V pool-autostart --disable "$n" >/dev/null 2>&1 || true
      $V pool-start "$n" >/dev/null 2>&1 || true
    fi
  done
fi

echo "installed: $(systemctl --user is-enabled ddk-field-live-autostart.service) / $(systemctl --user is-active ddk-field-live-autostart.service)"
