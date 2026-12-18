DIGITAL DROPKICK   /   FIELDSTATION   /   NIGHT SHIFT 1.0

Offline bench

  Double-click NIGHT-SHIFT.html in the top folder. It is self-contained.
  Use an up-to-date browser with JavaScript. No installation or internet
  connection is needed. For a customer machine, use a separate verified
  copy of just the HTML page on disposable media. Keep the TUF private.

  Choose a test. Look at the actual hardware and mark Pass or Issue.
  Results lets you recheck, reset or save a plain text summary. Only the
  date, test names and manual verdicts are exported. A reload clears them.

  Display          Pick a pattern, Fill screen, then arrows or a click.
                   Esc or a double tap leaves the full-panel view.
  Keyboard         Click the keyboard. Check press, release and key chords.
                   This is a US-style reference. OS shortcuts can intercept.
  Mouse & touch    Drag across the grid. Try a second finger and the wheel.
  Speakers         Start with low speaker volume. Test each channel by ear.
  Camera & mic     Only with permission. Each input starts separately.
                   Stop both, hide the page or switch tests to release them.
                   No recording function. Browsers can refuse local access.
  Gamepad          Press a button and check stick return and button response.
                   Browser recognition and mapping vary between devices.

  Hardware tests are manual checks. Use the host browser for physical
  devices. A browser or OS limitation can look like a hardware problem.

After hours

  Lunar landing    Tap Start flight. Aim just right of center at the mint
                   pad. Use right thrust, then left to cancel sideways drift.
                   Brake with short upward bursts. Keyboard arrows, A W D,
                   touch and standard gamepad controls are available.

  Live Lab         A separate desktop shortcut on the prepared Linux Acer.
                   The browser page has no access to the hypervisor.

Live Lab on the Acer

  Mount the TUF. Shut down either regular VM and wait for its lock to
  release. Double-click FieldStation Live Lab on the Acer desktop. Choose
  an image, RAM and CPU, then start. The launcher checks the complete ISO
  against a local hash before every boot. Keep the drive connected.

  Fedora Astronomy 45     Sky and science
  Fedora Games 45         Lightweight games with software graphics
  Linux Mint 22.3         Cinnamon
  Debian 13.6             Xfce
  Xubuntu 24.04.3         Ubuntu and Xfce

  Night Signals           Arcade • press Start or Enter
  Haiku R1 beta 6         Choose Run in live mode
  FreeDOS 1.4             Legacy BIOS • live mode only
  Puppy Linux             TrixiePup • skip saving
  FreeBSD 15.2            Choose Shell at Welcome
  Ubuntu Studio           Try Ubuntu Studio • creative apps

  FreeDOS uses legacy BIOS and 512 MiB. The basic DOS shell works.
  Some packages stay on CD even with more RAM. Use FDIMPLES as needed.
  Choose Start or Try in the boot menu. On Fedora use the first Start
  option to skip a duplicate media check. Give it up to a few minutes.
  Close the installation offer. If the desktop is small, adjust the
  guest's display resolution. Ctrl+Alt+G releases a captured pointer.

  Live Lab runs one local KVM guest at a time. There is no virtual hard
  disk, sound, network, clipboard integration, USB passthrough or shared
  folder. Only the selected ISO and temporary firmware are attached.
  Do not treat an experimental guest as a security boundary. Use trusted
  media only. No guest files or installed apps survive closing the VM.

  Shut down in the guest or close its QEMU window to discard the session.
  Wait for Live Lab to confirm the drive lock has cleared. If a lock
  remains after a crash, verify all hosts are stopped before recovery.
  Eject the TUF before unplugging. The main Acer picker stays separate.

Recovery

  The Python files, art and disc list in this directory are reference
  copies of the installed Acer helper. They require its enrolled FieldStation
  launcher, Python 3, GTK 3, KVM, OVMF and QEMU. Use a verified local copy.
  This package changes no boot entries and adds no login tasks. It does
  not provide Windows or Mac VM support. Use only the matching 11-image list.

  SHA256SUMS in this directory covers this add-on separately. Paths in
  the manifest are relative to the top of the TUF or the NAS library.
  Verify against a known-good independent manifest before restoring.
