# FieldStation Live 1.0

Private build for the Digital Dropkick 512 GB kit. The stock DD-FieldKit
v0.3.1 guest launcher remains a separate baseline. The enrolled Acer picks
up the host-side extension on the next mount. Windows and Mac retain their
own browser libraries.

## Rebuild inputs

Use a private Linux build directory with the extracted project, meta, work
and picker folders. Preserve exact source hashes. The published ISO itself
is the easiest source for its original assets.

* Debian Live 13.6.0 amd64 Xfce ISO with SHA-256
  55970efe1bfe6455ce9d662a034d123cbfc16f9ac7a4a9db89f8e61b09de3faf
  as work/debian.iso. Extract live/filesystem.squashfs as work/root.sq,
  boot/grub/grub.cfg as work/grub.cfg and its sha256sum.txt and md5sum.txt
  as work/base-sha256 and work/base-md5.
* Use the Debian mirror pool paths and SHA-256 values in
  meta/selected-packages.json for work/debs/NAME.deb. These payloads form
  a read-only live layer. Their files are overlaid without dpkg registration.
* Copy the four fieldstation GGUF files from the disc into work/models
  or fetch them per project/app/models.json. The pinned CPU binaries are
  llama.cpp b13435 for Ubuntu x64 under work/llama/llama-b13435.
  Keep their symlinks. The disc's fieldstation/cpu directory has that subset.
* Extract opt/fieldstation/runtime from live/zz-fieldstation.squashfs as
  work/runtime. The alternate project/runtime.py bundle function needs
  matching Ubuntu amd64 packages. Verify the provided component manifest.
  GTK 3 typelib files come from the same Ubuntu release as the guest.
* Use Python 3.11+, a C compiler with static libc, unmkinitramfs, cpio, zstd, xorriso, squashfs-tools, dpkg-deb and the existing
  generated art. No privileged staging mounts are required.
  Run python3 -B project/build.py ID OUTPUT.iso full with a new ID and
  unused path. The image contains no Ubuntu disk, TPM or credentials.

## Enrolled Acer helper

Verify the archive against the private library manifest before extraction.
The picker folder includes the prepared launcher. On the matching Acer,
with the guest shut down and the picker closed, use
python3 -B project/picker/install.py --install from a trusted local copy.
Use --restore followed by the printed folder to undo that update.
Reopen via START-Linux.sh. This requires the existing native enrollment.
The shared source archive does not enroll computers or back up the guests.

### Desktop startup on the enrolled Acer

Use the private tree rendered by `tools/bind.py`. The two service templates
under `project/picker` are for the signed-in user's systemd manager. A
watcher started by `default.target` can claim the lock before the display
exists. Both units now follow `graphical-session.target`. The watcher puts
each picker in its own scope so the watcher can stop independently.

Before upgrading, shut down both guests normally. Check for no managed
save, no QEMU, no VM lock and no pending cleanup. Suspend any active VM
auto-recovery first so it cannot launch a guest during maintenance. Close
the idle picker with its Close button and stop the old watcher. Never
stop an old watcher unit while it still owns a running guest.

1. Record which units are enabled. Back up their files from
   `~/.config/systemd/user` and move this kit's
   `~/.config/autostart/ddk-fieldstation-<kit-id>.desktop` outside the
   autostart directory. Leave other enrollments alone.
2. Run the enrolled helper install above. Keep its rollback path. Copy
   the rendered `ddk-field-live-launcher.service` to the user unit directory.
   Only migrate `ddk-field-live-autostart.service` on a host already using
   the separate local `app/supervise-live.py`. It can start Saved with
   networking automatically. The picker alone does not need that service.
3. Run `systemctl --user daemon-reload`, then
   `systemctl --user reenable ddk-field-live-launcher.service`. Reenable
   the supervisor separately only if previously enabled. This moves the
   startup links from `default.target.wants` to `graphical-session.target.wants`.
4. In GNOME run `systemctl --user start ddk-field-live-launcher.service`.
   Check that one watcher holds the lock and the mounted drive opens a
   visible picker. An existing picker should open in a new browser window.
   Check `logs/launcher.log` under the kit's local enrollment if it fails.
   Leave a stopped supervisor for the next graphical login unless an
   immediate VM start is intended.

For rollback, repeat the idle checks and stop the watcher. Use the
matching installer with `--restore`, put back the archived user units and
login entry, reload systemd and reenable only the previously enabled
units. A user service restart can trigger VM recovery.

## Recovery

Back up VM and Fieldstation as a pair from one shutdown. Reuse the same
work volume UUID, disk size and profile. A mismatched work disk,
foreign USB volume or absent KVM runtime can prevent a persistent start.
Repair the matching enrollment or use the temporary session. Never assume
a session is persistent until FieldWork is shown as attached.

## December 18 Atlas inputs

For the complete remaster use the matching FieldStation512 Git checkout.
Its tools/prepare.py checks the private inputs before preparing the work
directory, including the OpenZIM utilities, radio and incident indexes,
Tailscale tarball, gocryptfs package and offline model weights. The ZIP
preserves the matched picker and Live source. It omits the build cache
and all private account state. The portable Ubuntu sign-in script runs
only from the trusted disc inside the Ubuntu guest.

## Celestial edition

The private ZIP includes project/art/chart.html for an offline guest build.
A full checkout generates it from celestial/sky.js and gravity.js instead.
Keep the matching picker/app/ui.html and the pinned library page hashes.
After changing pages in a checkout, run tools/library.py and then
tools/celestial.py from FieldStation512 before preparing the enrollment.
The star map in the guest only navigates the Live console.

## Saved sessions and local enrollment

The initramfs keeps Debian's generic persistence search disabled. Its
ddk.saved boot path checks the kit disk before mounting the overlay at
/run/live/ddk/store/.ddk-system-v1. Keep this hidden directory with the
entire FieldWork disk. Temporary RAM bypasses the overlay. The exitrd
unmounts the saved root at shutdown. For a fresh build the masked password
script is in the guest layer. On the December 19 upgrade the same prompt
is supplied by the retained writable layer. Keep the two together.

The Ubuntu guest has its own /etc/systemd/system/ddk-enroll.service.
For the matching uninitialized Ubuntu guest only, install ddk-first-login
as /usr/local/lib/ddk-first-login (root, mode 0755) and put
ddk-enroll-override.conf in /etc/systemd/system/ddk-enroll.service.d/
as 20-masked.conf (root, mode 0644). Preserve its enrolled marker and
the original service. Remove the drop-in to use the original service.
Never deploy a shared password or copy an identity between guests.

With a disposable disk, start Saved, create separate home and FieldWork
files, shut down cleanly, boot RAM, verify absence, and boot Saved again
to verify their return. Test both firmware menus and check ext4 offline.
The enrolled Acer's Onsite Ethernet selection uses a fresh macvtap and
the guest's stable MAC for one boot. Verify the lease on the site router.
