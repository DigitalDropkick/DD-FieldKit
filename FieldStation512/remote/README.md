# FieldStation · First flight

## Start on the computer holding the SSD

Use the TUF on trusted machines. Anyone with write access to the SSD can alter its trust list and files. Use a disposable verified copy of the tools on a suspect computer.

- On the enrolled Acer choose **Wi-Fi remote** in the picker. It starts the trusted Tailscale listener. Manual picker command if needed is `bash /run/media/astro/Ventoy/Fieldstation/START-Linux.sh`.
- For the portable library open the **1-START** file for your system at the top of the drive. Choose the private adapter and **Start remote**. No watcher or new service is installed. Respect device policy if the unsigned program is blocked. Choose **OPEN-TOOLS.html** for standalone tools.
- Leave the host tab open. Use the complete HTTPS address and port or scan the QR. An enrolled device opens the library automatically. Only one remote browser session is active at a time. Tools run in that browser and downloads stay on that device. Run native packages on the appropriate computer.

## Manage devices from the host

1. For a new device select **Add a device**. Within two minutes open the link and tap **Request access** on the new device. Match the digits on both screens before approving. You can label it.
2. **Allow once** expires on disconnect or at the end of this share. **Remember device** saves its fingerprint on the SSD until you remove it. **Trusted devices → Remove** clears the saved permission and disconnects the active device. Disconnect alone blocks automatic reentry for this share. Stop and restart sharing to permit automatic reentry.
3. An approved session begins with tools only. On the enrolled Acer, **Enable VM control** grants this connection access to launch and use guests, including signed-in applications. Choose CPU and RAM before boot. Live starts offline. Ubuntu uses its enrolled configuration. Shut down inside the guest or with the picker. Closing a remote session leaves the VM running.
4. Use **Stop sharing** and then **Close companion**. Shut guests down separately before ejecting the SSD. Shares expire after two hours, if the host page stops checking in for about two minutes, or when the volume disappears. Browser power saving can interrupt check-ins.

## Returning to the remote

If a different browser on the same trusted device holds the session, choose **Reconnect here**. A stale tools-only session on that device can be replaced automatically after 15 seconds without activity. The prior connection closes and guest access needs new host approval. For a different device, choose **Disconnect device** on the host first. Stop and restart sharing to restore automatic entry for a deliberately disconnected device.

## Two connection methods

**Tailscale on the prepared Acer.** Connect the other device to the tailnet and use the HTTPS name with port 43751. [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) provides TLS on a temporary foreground route to a private Unix socket. FieldStation verifies the source with the local daemon's [WhoIs](https://tailscale.com/docs/reference/tailscale-cli#whois), matching the exact node address and saved stable node identity. A changed or unverifiable identity is denied. Trusted devices can reach this mode beyond local Wi-Fi if the tailnet policy permits. No public Funnel, ACL change, new certificate setup or persistent Serve configuration is required. The Linux host needs an existing working HTTPS tailnet service on 443 and permission to run Serve. The remote does not edit existing listeners. An unavailable route leaves sharing off.

**Local Wi-Fi on a trusted private subnet.** For an unprepared computer, select a private IPv4 adapter. HTTPS uses port 43752 and a temporary self-signed certificate. Compare the fingerprint on the host. If you cannot verify the certificate, use local tools. Never install a root certificate for this. A remembered browser signs a fresh challenge with a non-exportable P-256 key kept in its own site storage. Use the same browser profile and address. Changing addresses, private browsing, storage restrictions or clearing site data can require fresh enrollment. Without supported storage use **Allow once**. This path has its own enrollment even for a device already recognized on Tailscale.

The private registry `Fieldstation/state/RemoteDevices.json` contains device labels and fingerprints. It remains on the drive outside the download catalog, static NAS copy and Git repository. Restoring only the static library requires fresh enrollments. The companion never serves a raw directory, cases, private profile, personal tools or VM disks. The host controller listens on IPv4 loopback.

## Build and recovery

The portable builds target x64 and ARM64 on Windows, macOS and desktop Linux. The station VM bridge additionally requires the enrolled Linux/KVM picker, working libvirt Python bindings, the system noVNC modules in `/usr/share/novnc` and an eligible guest. Ubuntu uses [libvirt graphics](https://libvirt.org/html/libvirt-libvirt-domain.html#virDomainOpenGraphicsFD) and Live uses a private [QEMU](https://www.qemu.org/docs/master/system/invocation.html) display socket. The browser loads [noVNC](https://novnc.com/noVNC/docs/API.html) from this host. No LAN VNC listener or host desktop streaming is enabled.

In the source repository run `bash remote/build.sh /path/to/new-overlay` from FieldStation512 on Linux with Go 1.26.4. It builds the six executables and copies licenses and launchers. Check the output against catalog/shared.sha256. For a changed build, review remote/public.sha256, the two embedded artwork copies, both dual.py pins, the install.py pin and the prior installed picker hashes before packaging. Use the private rendered picker installer with guests off. Keep the previous picker folder and matched library together for rollback. The executable in the enrolled user directory has a content-specific name. Restoring the prior picker leaves the new helper idle.

Run `go test -buildvcs=false ./...` in remote. For the optional browser test supply FIELD_TEST_LIBRARY pointing to a verified library, Node with Playwright and Chrome. From FieldStation512 run `xvfb-run -a python3 -B tests/remote_guest.py "$VENTOY"` for a diskless QEMU test using an isolated adapter on loopback. This tests the browser path separately from physical clients and enrolled disks.
