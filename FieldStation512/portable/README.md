# FieldStation from a running desktop

Open **0-START.html** for the illustrated guide. Use the **1-Tools** file for your platform for offline repair tools. Windows and Mac open the existing library which detects the browser platform. Linux opens the package list with a link to the whole library. A browser can show the VM instructions. Start the actual picker in the drive folder.

| Running computer | Open from the TUF | Saved desktops |
|---|---|---|
| Windows 10/11 x64 | 2-VM-Windows.exe | FieldStation with bundled software emulation. Ubuntu requires an already configured default x86-64 WSL 2 distribution with WSLg, Bash and the drive accessible and executable in WSL. |
| x86-64 Linux | 2-VM-Linux.sh | Both with bundled QEMU. X11 or XWayland and a browser with xdg-open required. KVM is preferred. |
| Intel or Apple silicon Mac | 2-VM-Mac.command | FieldStation with a compatible existing QEMU installation with Cocoa in /usr/local/bin or /opt/homebrew/bin. Emulation can be slow. |

On Linux choose **Run as a Program**. If the file opens as text, open a terminal at the drive root and run `bash ./2-VM-Linux.sh`. On Mac open the command in Finder. Keep any launcher terminal open until the guest exits. These are private, unsigned builds. Respect host execution policies. If blocked, open 0-START.html and use the offline tools. Nothing installs or enables WSL, hypervisor features, drivers, services or enrollment automatically.

## On site

1. Use trusted computers with permission. A host can access a connected disk and observe guest input. Bring a separate verified copy of public tools to a suspect machine.
2. Choose FieldStation (80 GiB) or Ubuntu (120 GiB). Leave the suggested CPU and RAM or adjust within the limits shown. Choose internet sharing only on a trusted network. Ubuntu may reconnect to Tailscale. For standalone DHCP use **Adjust → Onsite Ethernet** in the enrolled Acer picker.
3. Click Start. Allow extra time for software emulation. FieldStation starts Saved by default. For a temporary boot choose RAM in its boot menu. Sign in as `ddropkick` with your own password. The VM has no direct access to the host disks. Work on the host through the toolbox.
4. Shut down inside the guest. Wait for the picker to confirm shutdown, close it, then eject using the host. A missing shutdown confirmation leaves a safety lock. Verify the guest has exited and inspect the drive on the Acer before recovery. Do not remove a lock on a running VM.

The portable picker listens on loopback only and serves its own UI. It does not enable Wi-Fi sharing. Find the original Wi-Fi and Windows enrollment launchers through **Tools → Shortcuts**. **Tools → 0-Library.html** links to the other stations. Show hidden files to reach the original paths directly. The original USB boot menu remains available from the machine’s boot device menu.

## Private rebuild

From the portable source directory on the Acer, run `go test ./...` and `go vet ./...`. Use Go 1.26, Python 3 with Pillow, Cairo and Rsvg, gcc, x86_64-w64-mingw32-windres, 7z and objdump. Run `/usr/bin/python3 build.py DRIVE LINUX_RUNTIME WINDOWS_INSTALLER EMPTY_OUTPUT_PATH` on a trusted kit. LINUX_RUNTIME is the matching output of live/project/runtime.py. The Windows input is [qemu-w64-setup-20261218.exe](https://qemu.weilnetz.de/w64/), pinned by SHA-512. These private binaries are bound to the local profile and disk identity using hashes. Keep the build, machine profile, TPM state and disks out of Git. The output directory must be new and separate from the drive. Review before installing. Keep the previous kit when rebuilding.

The two runtime manifests identify the exact files used. Upstream [QEMU source](https://www.qemu.org/download/), [Windows builds](https://qemu.weilnetz.de/w64/) and [swtpm](https://github.com/stefanberger/swtpm). This is a private kit. Review source and license obligations before redistributing any build.

## Drive layout and rollback

Copy the staged files into the matching locations on the original exFAT root after checking for conflicts. With all guests off, run `python3 layout.py apply DRIVE` from the source directory on Linux. The script verifies the overlay checksums and records the original hidden attributes in Tools/VM-Chooser/layout.json. It uses those attributes plus a .hidden list for supported file managers. Hidden files remain accessible.

Run `python3 layout.py restore DRIVE` to show the original entries again. The extra shortcuts remain usable. For a full rollback, first restore the layout, then move the added files listed in Tools/VM-Chooser/SHA256SUMS and that manifest off the drive. Leave the original Tools folder in place.
