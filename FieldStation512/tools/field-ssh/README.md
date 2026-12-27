# Saved FieldStation SSH

Render a private copy first. Run the following from this directory with
reviewed Tailscale IPv4 addresses. Use a new destination outside Git.

```sh
python3 -B render.py ~/field-ssh-private --live "$LIVE" --ubuntu "$UBUNTU" --acer "$ACER" --iphone "$IPHONE"
cd ~/field-ssh-private
```

Use the rendered copy for all deployment steps. The source templates
contain placeholders. Keep generated media local.

Run `python3 -B connect.py` on the Acer after the initial DDKSSH session
is reachable and the SSH host key is trusted. The installer expects the
enrolled Live guest, its saved overlay, OpenSSH server, nftables and masked
stock ssh.service and ssh.socket. It preserves existing authorized keys.
It checks sudo access and adds ddropkick to the sudo group if absent.
It does not edit sudoers.

On each networked boot, unlock Network → Tailscale with CONNECT. The
launcher starts ddk-field-access.service after verifying the guest address.
LOCK stops the bound service. A failed SSH startup leaves inbound traffic
shielded. While connected, other services remain subject to tailnet policy.
Only the Acer and iPhone Tailscale IPv4 addresses can enter TCP 22.
The public key shared between Termius clients does not authorize other IPs.

Verify from the Acer with `ssh ddropkick@@LIVE_IP@`. Check the service
after reconnecting with `systemctl status ddk-field-access`. The initial
DDKSSH session uses ddk-field-ssh until LOCK.

To retire the integration run `python3 -B connect.py --restore` on the Acer,
then LOCK locally inside FieldStation. This restores the previous launcher
and leaves the inert service, backup, keys and SSH guard in place.
After LOCK, to remove only the runtime guard, use the guest console and
run `sudo nft delete table inet ddk_field_ssh`. Never flush the ruleset.

## Ubuntu Saved

Run `python3 -IB ubuntu.py --build /path/to/private/ubuntu.iso` from this
directory on the Acer. Keep the generated disc outside Git. It contains
only the selected public keys and the setup scripts. Attach it read-only
to the running Ubuntu guest. In UBUNTUSSH open a terminal and run
`bash go` as ddropkick. Ubuntu must already be enrolled with its saved
Tailscale address. The installer masks the regular SSH listener and
enables the Tailscale daemon and a systemd timer. It leaves sudo policy
alone. As on Live, turning shields-up off makes other services subject
to the existing tailnet policy.

Connect with `ssh ddropkick@@UBUNTU_IP@`. The sync timer follows
the Tailscale address and connection state every ten seconds. If you
manually re-enroll with shields-up, the listener remains unreachable
until inbound access is allowed again. Test locally with
`python3 -B test_ubuntu.py` and check the active guest with
`systemctl status ddk-ubuntu-ssh-sync.timer ddk-ubuntu-ssh.service`.

To disable access from the Ubuntu console, run
`sudo systemctl disable --now ddk-ubuntu-ssh-sync.timer`, then
`sudo systemctl stop ddk-ubuntu-ssh-sync.service ddk-ubuntu-ssh.service`
and `sudo tailscale set --shields-up=true`. This leaves the SSH guard,
listener masks and authorized keys in place.

## Unattended Live on the enrolled Acer

This option uses the existing encrypted vault. An encrypted systemd credential
lives on a separate one MiB virtual disk on the Acer. The corresponding
systemd host key lives in the saved VM. Anyone with both disks and sufficient
privileges can unlock this identity. Keep both private. Do not include the
credential disk in the USB image or source archive. Use only a trusted VM.

1. Verify the manual Live SSH integration first. With both guests stopped,
   install the updated local picker. In the enrolled kit directory beside
   host.json, create a new empty disk once with the following command.
   It refuses to overwrite an existing file.

   ```sh
   python3 -c 'import os; os.umask(0o077); open("live-access.raw","xb").truncate(1048576)'
   ```

2. In the private rendered directory run `python3 -IB live_boot.py --build`.
   Attach live-setup.iso read-only as USB storage for the initial networked
   Live boot. Sign in locally to the saved desktop. If already connected,
   choose Network → Tailscale → LOCK. In the LIVEBOOT volume run `bash go`.
   Enter the vault passphrase at the local prompt only. The helper validates
   the passphrase before saving the encrypted credential. No plaintext
   passphrase is written by the helper.
3. Quick launch now shares host Internet via NAT. The saved guest checks
   for its dedicated device, existing FieldWork volume, vault and network,
   then connects Tailscale and starts OpenSSH before desktop login.
   Adjust with networking unchecked still starts offline. The remote
   picker continues to start Live offline. Portable hosts without the Acer
   disk retain the original manual unlock path.
4. Check `systemctl status ddk-live-boot ddk-tailscale ddk-field-access`.
   LOCK disconnects until a manual unlock or the next networked boot.
   To retire unattended startup, run `sudo systemctl disable ddk-live-boot`
   in Live, use LOCK and shut down. With the guest off, move the access
   disk out of the kit directory to private storage on the Acer. This
   also restores offline quick launch. Keep the manual vault passphrase.
