from pathlib import Path
import json
# Each item lists the actual next check, the safe intervention and the proof of repair.
def a(title,url):return (title,url)
winrec=a('Windows Recovery','https://support.microsoft.com/en-us/windows/recovery-options-in-windows-31ce2444-7de3-818c-d626-e3b5a3024da5')
sfc=a('Microsoft system file repair','https://support.microsoft.com/en-us/windows/using-system-file-checker-in-windows-365e0031-36b1-6031-f804-8fd86e0ef4ca')
clone=a('TestDisk and PhotoRec','https://www.cgsecurity.org/wiki/TestDisk_Download')
macrec=a('macOS Recovery','https://support.apple.com/en-us/102518')
firstaid=a('Disk Utility','https://support.apple.com/en-us/102611')
diag=a('Apple Diagnostics','https://support.apple.com/en-us/102550')
safemac=a('Mac safe mode','https://support.apple.com/guide/mac-help/start-up-your-mac-in-safe-mode-mh21245/mac')
firm=a('Apple firmware procedure','https://support.apple.com/en-us/108900')
install=a('Bootable macOS media','https://support.apple.com/en-us/101578')
entries=[]
def guide(platform,title,keywords,steps,tools,refs=()):
 entries.append(dict(platform=platform,title=title,keywords=keywords,steps=steps,tools=tools.split(),refs=refs))
guide('Both','First five minutes','triage intake hardware report initial health inspection',[
'Confirm the authorized scope. Record the symptom, last good state, recent changes and what data matters. Keep keys with the owner. Shut down and escalate for liquid, heat, a swollen battery or burning smells.',
'Listen for unusual drive noise and check for dropouts before scanning. For unstable media use the recovery workflow first. For a stable system verify a separate backup by opening representative files.',
'Use the matching bench check on a trusted machine. Review it locally and run with ordinary permissions. It prints a short summary. “Unavailable” means to check manually. Never weaken execution policy or Gatekeeper to run a tool.',
'On Windows, open PowerShell in Tools / Repair / Windows and enter .\\Windows-Check.ps1. On Mac, open Terminal, type /bin/sh followed by a space, drag Mac-Check.sh into the window, then press Return.',
'Make one reversible change. Reboot if needed, repeat the failing action twice and confirm backup access, connectivity and protection still work. Remove temporary tools with permission.'
], 'Windows-Check Mac-Check')
guide('Both','Drive failing or files missing','data recovery deleted photos partition raw format clicking ssd disk corrupted bitlocker filevault',[
'Stop writes and avoid repeated reads. If the drive clicks, disappears repeatedly or has irreplaceable data, power it down and discuss professional recovery. Skip repair scans, long tests and filesystem repairs on the original.',
'Confirm source and destination by model, serial and size. Use separate authorized encrypted storage with sufficient room. Keep the FieldStation drive and NAS tool library out of the destination list.',
'For stable media with read errors, a trained operator can use GNU ddrescue from SystemRescue with the original unmounted, a new image file and a persistent map on healthy storage. Retain the map. For healthy migrations use Clonezilla. Verify the image before proceeding.',
'Work on a disposable copy. Use TestDisk to list files and copy out what is readable. Try PhotoRec for carving if needed. Recover to a different disk. File names may be lost, and SSD TRIM or encryption can prevent recovery. Stop before partition writes.',
'Open several recovered files of different types with the owner. Keep an untouched image until the agreed retention period ends.'
], 'testdisk-Windows testdisk-Mac gsmartcontrol crystal iso-systemrescue iso-clonezilla',[clone])
guide('Windows','Windows fails to start','boot loop inaccessible boot device stuck startup repair winre blue screen bcd restart',[
'Disconnect nonessential accessories. Check whether firmware sees the OS disk. Record storage mode, boot order and Secure Boot state. A missing or unstable disk needs storage diagnosis first.',
'Have the owner locate the BitLocker recovery key privately. Use Windows Recovery or matching Windows setup media from Ventoy. Select Repair your computer, then Troubleshoot, Advanced options and Startup Repair.',
'If a change triggered the failure, choose the corresponding recovery option, such as uninstalling the latest update, System Restore or Safe Mode under Startup Settings. Preserve the backup first. Avoid guessing EFI partitions, changing controller mode or resetting the PC.',
'With external media removed, verify two cold boots and a normal sign-in. Check disk health, Device Manager, Windows Update and encryption status.'
], 'iso-win11 iso-win10 iso-hbcd',[winrec])
guide('Windows','Updates fail or Windows files are damaged','dism sfc corruption component store 0x800 .net windows update servicing install restorehealth',[
'Check the backup, free space, power, date, pending restart and exact error. Confirm stable storage. These commands change the running Windows installation. Use an authorized administrator Command Prompt inside that installation.',
'Run DISM.exe /Online /Cleanup-Image /RestoreHealth',
'After DISM succeeds, run sfc /scannow',
'If DISM cannot locate source files, stop and obtain a compatible Windows source for that release, language, edition and architecture. The online command targets the running OS. Do not apply it blindly in WinRE.',
'Use the .NET Framework tool only for a matching legacy Framework installation issue. Review proposed repairs and decline any unapproved report submission. Reboot, retry the exact update or application and check its result.'
], 'NetFxRepairTool iso-win11 iso-win10',[sfc,winrec])
guide('Windows','Crashes, freezes or slow sign-in','BSOD reliability history startup autostart memory ram application hangs high cpu disk usage',[
'Open Reliability Monitor with perfmon /rel. Match the first failure to recent software, driver or hardware changes. On repeated blue screens preserve dumps privately. Stop if disk errors appear.',
'In Process Explorer inspect CPU and handles. Use RAMMap for memory pressure. In Process Monitor filter to the affected app, capture one reproduction and stop. Traces can expose private paths and content. Avoid online lookups and uploads.',
'Inspect Autoruns and verify the publisher. Record the previous state, then disable one confirmed nonessential item with approval. Avoid drivers, security tools and management agents. Re-enable it if the symptom persists.',
'For independent RAM checks, use the appropriate Memtest86+ image on compatible PC hardware. Repeated errors call for hardware isolation. Verify normal boot and repeat the original workload.'
], 'ProcessExplorer RAMMap ProcessMonitor Autoruns DebugView Sigcheck iso-grub iso-memtest')
guide('Windows','Missing disk, USB, driver or printer','device manager storage VMD RST RAID controller ethernet network drivers WinPE scanner printer print spooler',[
'Check the cable and power first. Test one known-good direct port. Inspect Device Manager for the affected device and error code. UsbTreeView can confirm link speed, hubs and enumeration.',
'If setup cannot see the internal disk, verify firmware detection first. On a trusted system obtain the exact manufacturer’s signed storage driver for the device model, OS and architecture. Extract it and choose Load driver in Windows Setup. Preserve the original controller mode.',
'For printing, distinguish a failed local test page from an application issue. Confirm queue, port, address and spooler state. Ask before interrupting printing or cancelling jobs. Keep unrelated queues intact.',
'Retest after restart with the original accessory. Confirm the expected device and link speed, then print a harmless test page or read a test file.'
], 'usb Sigcheck ProcessMonitor',[a('Microsoft WinPE drivers','https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/winpe-mount-and-customize?view=windows-11')])
guide('Mac','Mac will not start','recovery safe mode apple silicon intel question mark folder no boot disk utility apfs first aid',[
'Identify Apple silicon or Intel. Disconnect unnecessary peripherals. Confirm backups and owner access to FileVault. Stop for a missing or unreliable drive. These Ventoy PC images are unsuitable for Apple silicon startup.',
'Apple silicon — Shut down, hold the power button to startup options and choose Options, then Continue for Recovery. For safe mode select the startup volume and hold Shift while choosing Continue in Safe Mode.',
'Intel — At power-on hold Command-R for Recovery or Shift for safe mode. Internet Recovery may need a network. Use an attached keyboard if startup keys are missed.',
'On healthy, backed-up storage in Recovery, open Disk Utility and choose View, Show All Devices. Run First Aid from the last volume upward through the other volumes, containers and finally the device. First Aid can change the filesystem.',
'If repair fails, preserve the data and stop before erasing. When appropriate use Recovery to reinstall macOS without erasing. Verify two normal starts, user files and a fresh backup.'
], 'Mac-Check mist',[macrec,firstaid,safemac])
guide('Mac','Blank screen or failed firmware update','DFU revive restore T2 firmware Apple silicon installer usb cable macOS reinstall ipsw',[
'Check power and display first. Record the Mac model and recent update history. For an Apple silicon or T2 Mac that cannot reach Recovery after a firmware failure, follow the exact Apple procedure linked below.',
'Use a second compatible Mac with macOS 14 or later, internet access, adequate storage and a USB-C cable supporting both data and charging. Confirm the correct DFU port and timing for that model.',
'Try Revive first in Finder. Restore erases the target Mac. Stop before Restore unless separately approved with a verified backup and a plan for Activation Lock. Never substitute a guessed model image.',
'Mist can obtain Apple installers and firmware online. For bootable macOS installation media use a separate expendable USB stick. Apple’s media creation process erases the chosen volume. Protect the TUF.',
'Verify the normal boot, owner sign-in and operating system version. Confirm access to existing data after a revive.'
], 'mist',[firm,install])
guide('Mac','Spinning beachball, battery or kernel panic','slow mac fan heat battery power charging startup memory extensions kernel crash activity monitor hardware tests',[
'Use Activity Monitor to check CPU, memory pressure and disk activity. Compare a normal start with safe mode. Confirm charging with a suitable known-good adapter. For battery damage or swelling, stop and arrange safe service.',
'For Apple Diagnostics on Apple silicon hold power until startup options appear, then hold Command-D. On Intel start while holding D. Record reference codes. Some tests need a network.',
'Compare login items, vendor extensions and running tasks. Use local results only. A third-party item is a lead for investigation. Confirm the responsible app and use its supported updater or uninstaller.',
'If rebuilding a specific cache or index is justified, check the macOS major version and select its matching OnyX package. Review only the relevant task and its side effects. Keep a backup. Avoid broad maintenance presets.',
'Restart and repeat the affected workload. Check sleep, wake, charging and file access before release.'
], 'Mac-Check coconutbattery etrecheckpro taskexplorer knockknock kextviewr onyx12 onyx13 onyx14 onyx15 onyx26 onyx27',[diag,safemac,a('OnyX compatibility','https://www.titanium-software.fr/en/onyx.html')])
guide('Both','Wi-Fi, DNS or network printer offline','ethernet DHCP VPN network wifi internet IP dns connection VPN firewall captive portal',[
'Determine whether one application, one machine or the entire site is affected. Compare a known-good client on the same connection. Check cabling, signal, time, link status, DHCP, default route and DNS configuration.',
'On Windows use the network adapter details and TCPView. On macOS use System Settings, Network, Details and the TCP/IP and DNS panes. Wireless Diagnostics can help isolate radio faults. Keep output local.',
'With permission, test an expected gateway and an approved service by address and name. A blocked ping is inconclusive. Verify whether VPN, proxy, captive portal or the target service explains the result before changing settings.',
'For printers compare the configured port with the current device address. Record any setting before changing it. Preserve remote access and avoid broad network resets. Confirm the original service works after reconnection.'
], 'Windows-Check Mac-Check TCPView netiquette')
guide('Both','Unwanted software or suspicious startup','malware popups adware browser hijack persistence unknown app security isolation defender suspicious package',[
'For a suspected compromise protect the writable FieldStation and NAS. Use a disposable copy of the necessary tools on separate media. Coordinate containment with the owner and preserve any required evidence before remediation.',
'Inspect installed software, browser extensions and startup items. Verify publisher, install source and timing. On Windows use local signature checks. On Mac review the package and login items. Keep reputation lookups, file submissions and cloud reports off unless specifically authorized.',
'For ordinary unwanted software, use the supported vendor uninstaller with approval. For confirmed compromise follow the incident plan from a clean device. Use current authorized security products. A high-risk host may require a trusted rebuild.',
'Check security, updates and startup after reboot. Verify browser settings, sign-in and the originally reported symptom. No single clean scan establishes a clean host.'
], 'Autoruns Sigcheck bcu knockknock suspicious-package taskexplorer')
guide('Both','Low space or a failed migration','backup compare copy clone imaging move files storage full folders big disk VHDX cleanup',[
'Measure storage usage first. Review the largest categories with the owner. Watch for cloud placeholders, snapshots, synced deletions and app libraries. Avoid deleting system files or local copies of unsynced work.',
'Use an independent encrypted destination. Confirm the destination has sufficient free space and supports needed permissions and metadata. On macOS use Time Machine or Migration Assistant for supported moves.',
'Use Disk2vhd only on healthy supported Windows volumes without BitLocker. Never disable encryption just for this tool. Windows disk imaging may include sensitive data. Keep the image private and test recovery in isolation.',
'Check file counts, representative hashes, permissions and actual openability. Compare copies before deleting anything. Retain the original until owner acceptance.'
], 'windirstat grandperspective Disk2vhd DiskView winmerge winscp seven keka iso-clonezilla',[a('Disk2vhd limits','https://learn.microsoft.com/en-us/sysinternals/downloads/disk2vhd')])
