# FieldStation · First flight

## On the computer holding the SSD

Use a trusted computer and a trusted private network. For a suspect PC use a separate verified copy of the tools. A computer with the SSD attached can read its files directly, regardless of the Wi-Fi password.

- On the enrolled Acer select **Wi-Fi remote** in the picker. If needed, run `bash /run/media/astro/Ventoy/Fieldstation/START-Linux.sh`. This is the route with guest control.
- Elsewhere open the **1-START** file for your system at the top of the volume. Choose Windows.cmd, Mac.command or Linux.sh. Linux users can run `sh 1-START-Linux.sh` from the volume root if the mount allows execution. These portable launchers offer the library on supported 64-bit hosts. They do not install a watcher, enable file sharing at insertion or launch a VM.
- **Open tools** launches the local library. For a very limited host or if the unsigned program is blocked, open **OPEN-TOOLS.html** directly. Respect device policy. The portable companion needs a desktop browser that opens local HTML files. On a managed system ask the administrator before allowing any new program or local network connections.

## Pair one device

1. Check the selected adapter and enter a unique session password of 12–128 characters. It is case sensitive. Leave blank for a fresh generated password. Select **Start Wi-Fi remote**. Keep this tab open.
2. On the same private subnet, scan the QR or enter the complete HTTPS address shown, including the port. The QR contains just the address. The server uses a temporary self-signed certificate. Verify the certificate SHA-256 fingerprint against the host. If you cannot verify it, use the local library. Never install a root certificate to pair. Guest Wi-Fi isolation and firewalls may prevent connections.
3. Enter the session password on the other device, then choose **Request access**. Match the six digits on both screens within two minutes. Approve **Allow tools** on the host. Only choose **Allow tools + VM control** on the enrolled picker if you intend to grant access to the full guest, including signed-in apps. Keep the host display private.
4. Choose an individual section or **All tools**. Browser tools use the remote device's hardware and downloads. To run a native package or collector, use the appropriate computer. Private files, personal additions, case directories, VM disks and enrollment folders are outside the download catalog. Large images are hashed on first use and can take time. Any downloaded copies remain on that device.
5. With guest access, choose a VM and adjust host RAM and CPU before starting. Live starts offline, Ubuntu uses its enrolled configuration. Open the guest screen once running. Touch acts as a pointer. Use **Keyboard** to send text. Power off inside the guest or use the host picker. Going back, disconnecting and stopping Wi-Fi all leave VMs running.
6. Choose **Disconnect device** to revoke the browser. Generated passwords rotate, a chosen password lasts for this sharing session. For a new password use **Stop sharing** and start again. Use **Close companion**, shut down any guest and wait for the picker to confirm shutdown before ejecting the drive.

## Scope and recovery

The administrator listens on IPv4 loopback. The share listens on a selected private IPv4 address for up to two hours. The program closes after about two minutes without host page check-ins or on loss of the drive. Browser power saving can stop check-ins. No internet, persistent service, firewall edit, port forwarding or NAS server is required. The user-selected password is checked with a salted in-memory verifier. Do not save the password in a shared browser. Requests are limited to one approved browser session and address. The host can end it at any time. Use a dedicated Wi-Fi network for sensitive work.

The portable builds target x64 and ARM64 on Windows, macOS and desktop Linux. The station VM bridge additionally requires the enrolled Linux/KVM picker, working libvirt Python bindings, the system noVNC modules in `/usr/share/novnc` and an eligible guest. Ubuntu uses [libvirt graphics](https://libvirt.org/html/libvirt-libvirt-domain.html#virDomainOpenGraphicsFD) and Live uses a private [QEMU](https://www.qemu.org/docs/master/system/invocation.html) display socket. The browser loads [noVNC](https://novnc.com/noVNC/docs/API.html) from this host. No LAN VNC listener or host desktop streaming is enabled.

In the source repository run `bash remote/build.sh /path/to/new-overlay` from FieldStation512 on Linux with Go 1.26.4. It builds the six executables and copies licenses and launchers. Check the output against catalog/shared.sha256. For a changed build, review remote/public.sha256, the two embedded artwork copies, both dual.py pins, the install.py pin and the prior installed picker hashes before packaging. Use the private rendered picker installer with guests off. Keep the previous picker folder and matched library together for rollback. The executable in the enrolled user directory has a content-specific name. Restoring the prior picker leaves the new helper idle.

Run `go test -buildvcs=false ./...` in remote. For the optional browser test supply FIELD_TEST_LIBRARY pointing to a verified library, Node with Playwright and Chrome. From FieldStation512 run `xvfb-run -a python3 -B tests/remote_guest.py "$VENTOY"` for a diskless QEMU test using an isolated adapter on loopback. This tests the browser path separately from physical clients and enrolled disks.
