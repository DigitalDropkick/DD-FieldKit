FIELDSTATION   /   OPEN THE LOCAL TOOLBOX

For any machine you trust
  Open OPEN-TOOLS.html at the root of the TUF or the private NAS folder.
  Windows and Mac browsers get the matching Tools view. Switch manually
  if browser privacy settings hide the platform. REPAIR-DESK.html starts
  with the guides. Both use files in this folder. Neither needs a server,
  a firewall exception, credentials entered in a page or internet access.
  The file links save local copies. Run any utility separately after review.
  If a link is blocked, use the listed path in Finder or File Explorer.
  For an infection case use separate disposable media and keep the TUF safe.

Optional auto-open on a trusted shop computer
  No watcher is installed automatically. A watcher depends on a signed-in
  desktop session. Never add a watcher to a customer computer. The sessions
  below remain visible. Run only one per user and close it with Ctrl+C.
  Copy this entire AutoOpen folder from a trusted verified copy to a private
  folder on the host first. Keep the watcher off removable and shared media.
  Inspect it before use. Keep normal script policy and platform protections
  enabled. If the watcher is blocked, use the double-click path above.
  Confirm your default handler for .html is a trusted browser.
  The checksum covers the HTML page only. It does not authenticate the USB
  device or the tool files. Compare package checksums and signatures before use.

Windows 10 or 11
  1. In your local copy double-click Watch-Windows.cmd as a standard user.
     It starts Windows PowerShell. The .ps1 file must sit in the same folder.
  2. Insert the TUF. Expect one page within several seconds. This version
     checks the exFAT label and volume serial, then the page size and hash.
  3. To opt in at future sign-ins, press Win+R, enter shell:startup and add
     a SHORTCUT to your local Watch-Windows.cmd. Remove only that shortcut
     to undo it. Close the watcher window to end the current session.
     https://support.microsoft.com/en-us/windows/experience/startup-boot/configure-startup-applications-in-windows

Mac with macOS 12 or later
  1. In Terminal type /bin/sh followed by a space, drag the local copy of
     Watch-Mac.command into Terminal, then press Return.
  2. Insert the TUF. The watcher expects the USB exFAT volume at
     /Volumes/Ventoy. It checks the mount, page size and hash. A conflicting
     volume name or denied removable media access will prevent auto-open.
  3. Optional login start after testing — only for the reviewed local copy.
     If the .command file is not executable, in Terminal type chmod u+x
     followed by a space, drag that one local file in and press Return.
     Test by double-clicking the local file. Add that file to Open at Login
     under System Settings, General, Login Items & Extensions if supported.
     On older systems look for Login Items under Users & Groups. Remove
     the entry to undo it. Control+C ends the current session.
     https://support.apple.com/guide/mac-help/open-items-automatically-when-you-log-in-mh15189/mac

Acceptance test
  Eject safely, wait at least eight seconds, then insert again. Expect one
  page per mount and no automatic tool execution. Check the correct platform
  is selected. Close the watcher and repeat to verify it stays stopped.
  The initial scripts were checked using simulated mounts on Linux. Confirm
  the actual insertion, browser and login behavior on each host.
  Formatting or changing the HTML can invalidate the pairing. Recheck the
  full library from a trusted system before replacing a local watcher.
  No URL is exposed on the LAN. No automatic updates. No login credentials.
