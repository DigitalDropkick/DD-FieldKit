# Fieldstation on Windows

## Current Fieldstation: preserved-state Linux backend

**There is no implemented Windows backend for this Fieldstation VM in v0.3.**
The new `portable-libvirt` profile puts the existing TPM/UEFI state on the drive
and uses compatible Linux runtimes on Acer/Flux. Moving those files to Windows
does not supply a compatible native hypervisor. Windows setup rejects this
profile and the original Acer-bound `libvirt` profile. Installing Python, native
QEMU or WHPX does not remove that limitation.

The inspected VM is x86_64, machine `pc-q35-10.2`, with
`OVMF_CODE_4M.ms.fd`, private UEFI NVRAM, SMM enabled, and an emulated TPM 2.0
using `tpm-crb`. Two native Windows limitations matter:

- **WHPX does not provide the SMM support required by this firmware profile.**
  QEMU's current x86 machine implementation enables SMM for TCG or supported
  KVM configurations; explicitly requesting SMM with an unsupported hypervisor
  fails. Source: https://github.com/qemu/qemu/blob/master/hw/i386/x86.c
- **Native upstream Windows QEMU does not enable its TPM emulation backend.**
  Its build configuration restricts TPM emulation to POSIX hosts. Switching
  Windows QEMU to TCG therefore does not preserve this TPM device, even though
  TCG supports SMM. Source:
  https://github.com/qemu/qemu/blob/master/meson.build

Do not remove TPM, disable SMM/Secure Boot, initialize a new TPM, or replace the
private NVRAM with a template to make the launcher accept this VM. Preserving
this guest on another host requires deliberate migration of its existing
firmware and TPM state alongside its disk and identity. Version 0.3 implements
that migration for Linux. The Windows setup below has no matching backend.
A full Linux runtime on the Dell remains a possible next step that must prove
virtualization and external-drive access separately.

## Windows source kit for other compatible guest profiles

This is a launcher and setup **source kit**. Python, QEMU, a guest operating
system and a VM disk are **not included**. The remaining instructions apply to
other guest profiles supported by the direct-QEMU launcher, after their
configuration has been validated in `Fieldstation/fieldstation.json`. They are
not instructions for making the current Acer-bound VM work on native Windows.
The launcher does not reset guest credentials or create a Tailscale identity.

Use Windows 10/11 on an Intel/AMD x64 computer for this first Windows release.
Application restrictions on a managed PC still apply. Windows on ARM is not
validated by this kit.

## First prepare the drive

The expected location is `<external drive>\Fieldstation`. The existing VM disk
stays at the path recorded in `fieldstation.json`; do not move or re-create it
to satisfy an example. For a compatible direct-QEMU guest, follow the main
README's supported configuration/import workflow before testing Windows. The
source VM must be fully shut down. An Acer-bound `vm.backend = "libvirt"`
profile remains unsupported on Windows.

The importer preserves its machine type, disk controller, MAC, guest UUID and
supported firmware state. The installed QEMU must support that machine type.
If the importer refuses an unsupported feature, resolve that issue before
trying Windows. Do not guess a replacement configuration.

## Runtime option A: install on a Windows computer

Use these steps only for a supported direct-QEMU guest profile.

1. Obtain Python 3.10 or newer for Windows x64 from
   https://www.python.org/downloads/windows/ . Use the current supported release
   appropriate for your Windows version. Verify that `py -3 --version` works.
2. Obtain a current stable Windows x64 QEMU build from the Windows link on
   https://www.qemu.org/download/#windows . The QEMU project links to Stefan
   Weil's Windows builds at https://qemu.weilnetz.de/w64/ . Keep the entire QEMU
   installation, including its DLLs, firmware and share directories.
3. If QEMU is not on PATH or installed at `C:\Program Files\qemu`, specify its
   full path when preparing the insertion prompt, as shown below. Consult the
   main README for manual launcher QEMU discovery/configuration.
4. Double-click `START-Windows.cmd`. The browser opens a local resource picker.
   It checks the guest configuration and available virtualization before start.

Python installation and QEMU installation are explicit setup actions. These
launchers do not download packages, enable Windows features, modify execution
policy, or restart Windows. Their Python detection disables Python-manager
automatic runtime downloads for that invocation.

## Runtime option B: deliberately prepare portable runtimes

This lets a compatible fresh Windows PC run the manual launcher without first
installing Python or QEMU on that PC. It does not guarantee hardware acceleration
or permission to execute external programs, and does not make the current
Acer-bound TPM/SMM guest compatible.

1. At https://www.python.org/downloads/windows/ select a supported release's
   **Windows embeddable package (64-bit)**. Extract the complete ZIP into
   `Fieldstation\runtime\windows-x86_64\python`.
2. Confirm that this directory directly contains `python.exe`, `pythonw.exe`,
   its `python3*.zip`, DLLs and `python*._pth`. Do not put an extra ZIP-named
   directory between `python` and `python.exe`. Do not add pip or Tk.
3. On a trusted preparation computer, obtain QEMU through the official project's
   Windows link above. Copy the **entire working Windows QEMU distribution** to
   `Fieldstation\runtime\windows-x86_64\qemu`. Confirm that
   `qemu-system-x86_64.exe` is directly inside `qemu` and that its DLL and firmware
   dependencies accompany it. Copying only the EXE is insufficient.
4. Keep the software's license files with copied runtimes. Use the distributor's
   release verification information; this kit does not invent download hashes
   or pin an unverified binary version.
5. Double-click `START-Windows.cmd` on the target Windows computer. If the
   runtime cannot load, read the console error; do not disable security software
   to force it to run. Test the prepared runtime on an appropriate spare Windows
   computer before depending on it during a service visit.

Official Python embeddable documentation:
https://docs.python.org/3/using/windows.html#the-embeddable-package

## Hardware acceleration

QEMU's Windows accelerator is **WHPX**. It needs the **Windows Hypervisor
Platform** optional feature and usable CPU virtualization. This is separate
from the full Hyper-V management tools.

On a computer you are preparing:

1. Open **Turn Windows features on or off**.
2. Enable **Windows Hypervisor Platform**, if it is available.
3. Accept Windows' administrative prompt and restart if Windows requests it.
4. Confirm virtualization is enabled in firmware if the acceleration check
   still fails; use that computer manufacturer's instructions.
5. Open the Fieldstation launcher again and inspect its readiness result.

Enabling the Windows feature or changing firmware settings is an explicit host
change; the kit does not do either. WHPX availability is tested by the launcher,
not inferred merely from the word appearing in `qemu -accel help`.

Official QEMU prerequisites:
https://www.qemu.org/docs/master/system/whpx.html

When hardware acceleration is unavailable, the launcher can offer explicitly
approved **software emulation (TCG)**. Expect substantially lower performance.
For field work, preparing WHPX ahead of time is preferable to relying on TCG.
This fallback applies only to otherwise compatible guest profiles; it does not
add native Windows TPM emulation.

## Enable the automatic insertion prompt on your own Windows computer

For a supported direct-QEMU profile, after its manual launcher is ready:

1. Close any existing Fieldstation launcher. Keep the guest shut down during
   setup.
2. Double-click `SETUP-Windows.cmd` as your normal Windows user. This installs
   only your user's insertion prompt; it does not need an elevated desktop
   service. It requires a usable QEMU executable before it creates the helper.
3. If QEMU is elsewhere, open a Command Prompt in the Fieldstation folder and
   run, using its actual installed location:

   ```bat
   SETUP-Windows.cmd --qemu "C:\Program Files\qemu\qemu-system-x86_64.exe"
   ```

4. The installer copies this kit's `app` directory to
   `%LOCALAPPDATA%\DigitalDropkick\Fieldstation\<kit UUID>` and creates a normal
   per-user Startup shortcut. If you used the drive's embedded Python, it also
   copies that interpreter locally. If QEMU came from the designated portable
   runtime directory, it copies the complete QEMU directory locally as well.
5. The helper starts now and at your next login. Inserting this configured drive
   opens the resource picker. It also notices the drive if it was present when
   the helper started. **The guest starts only after you choose Start.**

The Startup shortcut points to the local `pythonw.exe`/application copy and a
local `host.json`. The helper matches `kit_id`; a different USB device does not
become executable code merely because it is inserted. `kit_id` is a matching
identifier, not cryptographic proof of a drive's identity. The host uses its
trusted local QEMU path for this prepared workflow.

The Startup shortcut is created using built-in PowerShell and Windows' shortcut
COM interface. No `ExecutionPolicy Bypass` is used. If host policy prevents this,
setup reports the failure. Continue with the permitted manual launcher or ask
the machine's administrator to approve the normal setup.

You can install without starting the helper immediately:

```bat
SETUP-Windows.cmd --no-start
```

## Disable this computer's insertion prompt

From this drive's Fieldstation folder:

```bat
SETUP-Windows.cmd --uninstall
```

This removes only the exact Startup shortcut recorded for this kit, after
checking that it has not been modified, and writes `host.stop` so the watcher
exits on its next poll. It **does not stop a running guest**. Local application
and copied runtime files are retained so an active launcher is not damaged.
After shutting down the VM and closing all Fieldstation windows, remove the
exact kit UUID folder printed by uninstall if you want those files removed.

To inspect the Startup entry manually, press **Win+R**, enter `shell:startup`,
and look for `DDK-Fieldstation-<kit UUID>.lnk`. Do not remove other startup items.
For a source-kit update, disable the old prompt, close its launcher/guest,
remove that exact retained kit folder, then run setup from the updated kit.

## Moving the drive between computers

The current Acer-bound libvirt profile must still be started on Acer. For a
guest whose profile and complete state have been validated on both hosts:

Fully shut down the guest, wait for QEMU to exit, close the launcher and safely
eject the drive before disconnecting. Do not move a running/suspended VM
between hosts or bypass a lock. The USB disk remains the guest's storage while
it runs; unplugging it is a surprise storage removal.

On a fresh computer, double-click the manual launcher. A prepared Windows
computer can show the insertion prompt because it already has the helper.
An `autorun.inf` on an ordinary USB SSD cannot provide this on arbitrary PCs.
Microsoft's explanation:
https://www.microsoft.com/en-us/msrc/blog/2009/04/autorun-changes-in-windows-7

## Possible future Windows route: run the whole stack in Linux

A separately prepared WSL environment could run **Linux QEMU and Linux swtpm
together**. Running only swtpm in WSL while QEMU remains native Windows does
not add the missing native QEMU TPM backend. Microsoft's Mu Q35 documentation
uses Linux/WSL for its TPM workflow and excludes native Windows:
https://microsoft.github.io/mu_tiano_platforms/tpm/tpm_q35.html

That would be another backend, not a feature implemented by this kit. It would
need verified access to the disk, existing NVRAM and TPM state, compatible QEMU
and swtpm versions, and tested display/shutdown integration. Nested KVM/SMM
availability inside WSL is not universal and must be checked on the actual
computer; TCG may be the only usable choice. No WSL installation, nested
virtualization configuration, or security-state migration is performed here.

## Validation boundary

The installer can be syntax checked and its path/ownership/shortcut-generation
logic exercised without Windows. The actual `.cmd` launcher, Windows Startup
shortcut, WHPX backend, runtime dependency bundle and an otherwise compatible
guest must still be tested on a real target Windows computer. This kit makes no
claim that those device-specific tests were already performed. The current
Acer-bound Fieldstation profile is deliberately unsupported on native Windows;
its limitation is not merely an outstanding boot test.
