# Digital Dropkick FieldStation 512

Private recovery edition · December 18, 2026

## Run from a working desktop

Open **0-START.html** for the illustrated guide or use **1-Tools** for local repair tools and **2-VM** for the portable desktop picker. See the [portable launcher guide](portable/README.md) for host requirements and recovery. The Tools folder contains the library, VM runtime and Shortcuts for Wi-Fi and enrollment. The separate Ventoy USB boot path is unchanged.

## First flight and Wi-Fi

On the Acer choose **Wi-Fi remote** in the installed picker to start trusted Tailscale access. On other supported computers use **Tools → Shortcuts → WiFi** for private Wi-Fi sharing. For standalone tools choose **OPEN-TOOLS.html**. Trusted devices open the library automatically. Use **Add a device** to allow a guest once or remember it, and **Trusted devices** to remove it. Guest control is granted separately. [Pairing, limitations and build instructions](remote/README.md).

## Celestial edition

Choose **Star map** from the local Acer picker or any of the eight library pages. Hover, tab or use the left and right arrows to explore. Selecting a planet opens its destination. In the Live console the same map points to the eight diagnostics panels. **Return** or Escape dismisses the map. The direct controls are always available.

**Observatory** offers four illustrated instruments. **Gravity** runs a separate dust simulation. Drag to rotate, or focus its canvas and use the arrow keys. Adjust the mass or pause and reset. These interactions run locally, before any VM starts. The Acer picker can ask the host browser to open one of eight checked HTML pages. It accepts only the exact file names and SHA-256 values in the installed picker. The picker itself opens local files. The optional Wi-Fi companion serves a separately verified public catalog over HTTPS after pairing.

For the Ubuntu wallpaper, copy `fieldstation/vesper.jpg` from the DDK_FIELDSTATION optical disc to Pictures inside Ubuntu and choose it in desktop settings. Live applies Pelagos in the temporary Xfce session. The two persistent volumes keep their existing identities and contents.

See [the artwork and build guide](celestial/README.md) and [original prompts](celestial/PROMPTS.md).

## On the bench

Open **OPEN-TOOLS.html** for Windows or Mac. **REPAIR-DESK.html** opens on guides. An enrolled desktop watcher opens the local page when the drive mounts. Refresh any previous watcher using the matching instructions in Tools/AutoOpen. Unknown hosts need a manual launch. Use a disposable, verified copy of the relevant tools on an untrusted machine. Keep this drive off suspect hosts once it holds private accounts.

| Start here | What it does |
| --- | --- |
| Cyber / INCIDENT.html | Pick Windows, Mac or a router, then severity and scenario. Mark steps as you go, save JSON and print. Level 3 is an evidence hold. |
| Tools/Incident | Run Start-Windows.cmd in an approved Windows PowerShell 5.1 environment or Start-Mac.command on a modern Mac. Copy the whole folder. Use a separate, encrypted local case folder. |
| FIELD-ATLAS.html | Select a Kiwix reader, one of 52 archives, software, radio resources or additional boots. |
| RADIO.html and SCOPE.html | Search references, work out antenna lengths or inspect a local receiver export. No transmission or radio mode changes. |
| NIGHT-SHIFT.html and ARCADE.html | Bench checks and three offline games. Live Lab adds eleven temporary guest recipes on the prepared Acer. |
| My-Tools | Add new personal packages under Windows or Mac. Use the supplied Refresh page or matching script. Keep additions and the generated INDEX.css out of Git. |

### Weekly incident workflow

1. Record authorization, incident period and clock offsets separately. For active fraud prioritize a verified call to the bank from a clean device. Isolate ongoing threats safely. For preservation matters get incident response direction before running any tools.
2. Choose **Cyber**. Use the most serious applicable plan first. An elevated plan covers the exposure decision. A router plan records separate internal checks, provider evidence and outside validation from a genuinely independent connection. It does no packet capture, scanning or automatic configuration.
3. If approved, start the native collector on the affected PC or Mac. Select 1–30 days. Read **Coverage** and inspect the timeline, remote matches and startup changes. The survey covers selected system and user sources with caps. Neither a name match nor an empty list establishes what happened.
4. Start the matching menu action before remediation. Defender quick and full scans prompt separately and can quarantine files or use cloud services according to policy. On Macs review XProtect and update status. For an independent file check use ClamAV with current definitions on an authorized working copy. See [the incident guide](incident/guide.txt). Never collect secrets or customer data in source control or the assistant.
5. Choose **F** to rescan and close. Retain scans, Actions.tsv, Report.html and SHA256SUMS privately. Verify hashes and record a digest separately on trusted media. A live snapshot is limited and may be deceived. It does not replace a forensic acquisition. Load the saved checklist in the report after verifying the case and clocks. The printable overlay and notes stay in the browser. The underlying technician HTML still contains full inventories. Share only a reviewed export.

The Windows recovery card covers existing authorized administrators, local account questions or reset disks, owner recovery and separate administrator creation. Review backup, EFS and BitLocker first. No unauthenticated account modification is provided.

### Boot and storage

The existing Ventoy installation uses the [41 image aliases](recovery/ventoy/ventoy.json) on the PC. Check destructive tools before launching them. The secondary DDK_ATLAS disc is a read-only data volume. It does not appear as a boot option.

On the matching Acer use START-Linux.sh or the enrolled picker. The Live VM starts offline unless the Acer has an enrolled access disk. See [Tailscale-only SSH and startup](tools/field-ssh/README.md) for both saved guests. **Adjust** can give it user-mode NAT for one boot. On the Ventoy path, Live boots on the hardware. Ubuntu starts through a temporary KVM host. See [the complete quick start](live/project/FIELDSTATION.txt). Both paths require the correct storage and supported hardware. Neither Mac nor Windows launches those two persistent guests in this build.

For automatic opening at desktop login or drive insertion, follow the [Acer desktop service migration](live/project/BUILD.md#desktop-startup-on-the-enrolled-acer). The optional Live supervisor can also start a VM. Run `python3 -B tests/picker_startup.py` to test startup with synthetic mounts.

* **FieldStation Saved** uses the 80 GiB FieldWork disk for both its Linux overlay and files under `~/FieldWork`. Both firmware menus default to Saved. The first boot asks for the local `ddropkick` password. Only **Temporary RAM** bypasses the saved disk. Shut down before ejecting. Do not change the kernel or bootloader from the overlay. The kernel comes from the ISO.
* Open **Network → Tailscale** to unlock the existing encrypted FieldWork identity on each trusted boot. Use **LOCK** before leaving. A desktop password does not encrypt the rest of the disk. Never leave a signed-in guest unattended.
* **Adjust → Onsite Ethernet** attaches the selected guest directly to an approved LAN through the Acer's RTL8153. It requests DHCP using its own MAC. Single-client switch ports may block a second address. The local picker uses the operator's existing noninteractive sudo rights to open and remove a temporary macvtap. VM networking stays separate from remote picker access. Keep the adapter connected until shutdown. Use NAT when the uplink is Wi-Fi only.
* Ubuntu is an existing 120 GiB x86-64 guest with a matched UEFI and TPM set. Complete initial sign-in. From the DDK_FIELDSTATION disc enter `fieldstation` and run `bash Tailnet-Ubuntu.sh`. The guest holds its own state on the unencrypted portable disk. Verify both devices separately. Never place a login link, an enrollment key or a state file on the library or in Git.
* The offline assistant chooses among four Qwen3 models. Use `/books`, `/find @case remote`, `/read case:3`, `/find @mesh range test` or `/ask @ifixit laptop battery`. Source retrieval also works without inference. Use approved notes for each environment separately. Verify generated guidance.

## Recovery from Git and the private library

Git contains templates, catalogs, tests, build scripts and a compact optical layout. The private NAS library supplies binaries, books, model weights inside Live, original documentation and remaster inputs. Keep the NAS library and Git revision together. Respect publisher redistribution terms. Maintain a separate encrypted, offline backup of both VM disks, matching Fieldstation configuration, UEFI variables, TPM data and approved local notes after a clean shutdown. A library restore cannot recover those private files, enroll a blank machine or install Ventoy.

Use Linux, Python 3.11 or newer and a trusted mounted library. Run these commands from this directory. Use a new, empty destination path on a different filesystem with adequate free space. The staging command estimates space, copies and verifies every shared file and recreates the optical disc. It never partitions a device.

```bash
python3 -B tools/check.py
python3 -B tools/recover.py "$LIBRARY" --inventory
python3 -B tools/recover.py "$LIBRARY"
python3 -B tools/recover.py "$LIBRARY" --stage "$NEW_STAGE"
python3 -B tools/recover.py "$VENTOY" --tuf
```

`--inventory` checks the version manifest and file presence. The full audit reads all static bytes. The TUF adds the optical data disc, menu, theme and start guide. Its local Tools/STATIC-SHA256.txt also covers the private baseline launcher. Keep that manifest with the protected backup. To undo a static upgrade use the previous version of each replaced file, including its manifests, with both guests off. Preserve newer files separately before switching versions. Do not mix media and launchers from different sets.

### Remaster or update

Use the exact archived ISO for byte-for-byte restoration. For a changed build, use a verified matching drive and fresh private work directory outside Git. Review the drive layout first. `bind.py` reads the existing configuration and ext4 superblock to render local pins. It does not install software. The output is private. Use Python with Beautiful Soup, pdftotext, dpkg-deb, xorriso, squashfs-tools, and Linux utilities. Model extraction needs additional local space.

```bash
python3 -B tools/bind.py "$VENTOY" "$PRIVATE_BUILD"
cd "$PRIVATE_BUILD"
python3 -B tools/prepare.py "$LIBRARY"
python3 -B tools/library.py
python3 -B tools/celestial.py
python3 -B live/project/build.py trial "$NEW_ISO" full
```

Before deploying a remaster update its SHA-256, byte size in both dual.py files, manifests and any changed enrollment pins. Rebuild the pages and watcher hashes. Never overwrite a working kit with unverified output. The source ZIP in Tools/FieldStation contains the matched Live tree, with project, meta and picker in the archive root. Use the trusted local installer with the old picker closed and both guests shut down. Record its printed backup folder for `--restore`.

### Validation

Use `python3 -B tools/check.py` on a clean checkout. Run `node tests/saved-picker.cjs` for the local resource picker. Run `node tests/pages.cjs "$VENTOY"`, `node tests/cyber.cjs "$VENTOY"`, `node tests/test-auto.cjs "$VENTOY"` and `node tests/test-desk.cjs "$VENTOY"` with Playwright and Chrome. Run the case tests with a new temporary output directory shared by `pwsh -NoProfile -File tests/case-windows.ps1 -Target "$TEMP_CASE"`, `bash tests/case-mac.sh "$TEMP_CASE"` and `node tests/case-report.cjs "$TEMP_CASE"`. These are synthetic fixtures on Linux. Physical firmware, OS policies, permissions, individual vendor tools, real radio reception and private account sign-ins require separate checks.

From the rendered private directory run the upgraded launcher tests under
`live/picker` with `(umask 077 && python3 -B -m unittest discover -s tests)`.
The portable handoff fixture needs private permissions on its simulated
host files. A group-writable fixture correctly fails the ownership check. The Live
tests `python3 -B testapp.py` and `xvfb-run -a python3 -B testdesk.py`
run from `live` and use synthetic readings. The UI test needs Python GTK 3,
WebKitGTK 4.1, Pillow and Xvfb. Model selection fixtures do not run weights.
Validate actual inference separately with matching models and a nonprivate prompt.
