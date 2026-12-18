DIGITAL DROPKICK   /   FIELDSTATION 512   /   DECEMBER 17, 2026
Private technician library

Open REPAIR-DESK.html in a browser from the mounted drive or NAS folder.
The guide, package list and image list work offline. If a browser blocks a
file link, use the path under its name in Finder or File Explorer. The
plain text guide is in Tools/Repair/FIELD-GUIDE.txt. Nothing auto-runs.
The NAS copy is the install media and repair library. The live Ubuntu VM,
private firmware and launcher state stay on the portable drive.

01  Triage
    Check authorization, ownership, recovery keys and the backup before any
    changes. Preserve unstable media first. Use a separate protected disk for
    images and customer data. Never plug this writable kit into an untrusted
    machine. Use a disposable working copy of only the required tools.
    Do not send logs, files or hashes to outside services without consent.

02  Windows and Mac
    Tools/Windows holds seven original Acer utilities. Tools/Repair/Windows
    holds the newer packages. Tools/Repair/Mac includes separate OnyX builds
    by major version. Extract archives first. Verify signatures and platform
    compatibility on the target. Keep SmartScreen, Gatekeeper and execution
    policies in place. If blocked, stop and use a supported signed alternative.
    Some tools require admin approval, online components, purchase or a
    technician license. Check vendor terms for the job. No licenses are
    included. Keep this collection private. Do not redistribute it.
    Scripts are optional and reviewed with simulated data on Linux. No
    native Windows or Mac execution was confirmed during assembly.

03  PC boot images
    ISO contains all 35 files. ISO-CATALOG.tsv lists menu labels and origin.
    Use the PC one-time boot menu and Ventoy. Do not flash a selected ISO
    over this drive. ShredOS destroys data. Never boot it for diagnosis.
    OS installers may require internet, firmware, drivers or valid licenses.
    For Apple silicon use macOS Recovery. Mist needs a network to get Apple
    media. Never aim an installer creation utility at the TUF drive.

04  Integrity and recovery
    SHA256SUMS covers the 35 ISOs and shared library files. It does not cover
    a changing VM or the checksum file itself. On a trusted Linux workstation,
    from this folder, run sha256sum -c SHA256SUMS. On macOS use
    shasum -a 256 -c SHA256SUMS. In Windows PowerShell use Get-FileHash
    -Algorithm SHA256 with the specific file path, and compare the full value.
    Use a known-good separate manifest when checking for tampering.
    Tools/Repair/TOOL-CATALOG.tsv records the checks for each package.
    A local hash checks copy integrity. Archived images and vendor downloads
    have varying levels of publisher verification. Recheck before use.
    Refresh older software and confirm OS support from a trusted machine.
    For a missing file, copy the exact relative path from the other library
    and compare its SHA-256 before using it. Protect existing good copies.

Read Tools/FieldStation/FIELDSTATION.txt for both VM paths and local models.
