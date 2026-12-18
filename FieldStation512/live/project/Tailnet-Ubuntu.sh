#!/bin/bash
# Run from the trusted read-only FieldStation disc in the Ubuntu workstation only.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
if [[ $(id -un) != ddropkick || ! -f /etc/os-release ]] || ! grep -q '^ID=ubuntu$' /etc/os-release || ! systemd-detect-virt --vm --quiet; then
    echo 'Use inside the Ubuntu workstation only.';exit 1
fi
if ! command -v tailscale >/dev/null || ! systemctl is-active --quiet tailscaled; then
    echo 'Verify the installed tailscaled service.';exit 1
fi
mode=$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin).get("BackendState","Unknown"))')
case "$mode" in
    Running) echo 'Tailscale already running. Verify the device in the admin console.'; exit 0;;
    NeedsLogin|Stopped|NoState) ;;
    *) echo 'Review Tailscale state and device approval first.'; exit 1;;
esac
echo 'Ubuntu saves its own identity on the portable VM disk. Keep the TUF private.'
echo 'Use on a trusted host only. Keep the approval link private and check the account.'
echo 'New inbound connections blocked. No subnet routes, DNS override or Tailscale SSH.'
read -r -p 'Type CONNECT to continue. ' answer
[[ $answer == CONNECT ]] || exit 0
sudo tailscale up --timeout=4m --hostname=ddk-field-ubuntu --shields-up --accept-dns=false --accept-routes=false
echo 'Verify ddk-field-ubuntu in the device list. To disconnect, use sudo tailscale down.'
