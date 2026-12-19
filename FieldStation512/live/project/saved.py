"""Add a kit-bound writable layer to the stock Debian live initramfs."""
from pathlib import Path
import shutil
import mmap
import subprocess

PROJECT = Path(__file__).resolve().parent
ENTRY = "usr/lib/live/boot/9990-overlay.sh"
NEEDLE = 'cow_dir=$(trim_path "/run/live/overlay${dir}")'
HOOK = """
        if grep -qw 'ddk[.]saved' /proc/cmdline; then
            if grep -qw 'ddk[.]ram' /proc/cmdline || ! /bin/sh /scripts/ddk-persist; then
                echo "FieldStation Saved requires the correct writable FieldWork disk." >/dev/console
                panic "Cannot save. Power off and check the TUF, or select Temporary RAM."
                exit 1
            fi
            cow_dir=/run/live/ddk/store/.ddk-system-v1
        fi
"""

def patch(src, dest, unpacked):
    old = (unpacked / ENTRY).read_text()
    if old.count(NEEDLE) != 1:
        raise ValueError("Unrecognized live-boot overlay script")
    extra = dest.parent / "extra"
    script = extra / ENTRY
    script.parent.mkdir(parents=True)
    script.write_text(old.replace(NEEDLE, NEEDLE + HOOK))
    script.chmod(0o755)
    (extra / "scripts").mkdir()
    shutil.copyfile(PROJECT / "ddk-persist", extra / "scripts/ddk-persist")
    subprocess.run(['cc','-Os','-static','-s','-Wall','-Wextra','-Werror',
                    PROJECT / 'saved-shutdown.c','-o',extra / 'scripts/ddk-shutdown'],check=True)
    with src.open('rb') as base, dest.open('xb') as out:
        # Retain early microcode byte-for-byte. A trailing archive after a
        # Zstd frame fails on some kernels. Pack both CPIOs in one frame.
        with mmap.mmap(base.fileno(), 0, access=mmap.ACCESS_READ) as image:
            pos = image.find(bytes.fromhex("28b52ffd"))
            if pos < 0 or pos % 512:
                raise ValueError("Expected the Debian Zstd main initramfs")
            out.write(image[:pos])
        base.seek(pos)
        with subprocess.Popen(['zstd','-q','-T2','-3','-c'], stdin=subprocess.PIPE, stdout=out) as z:
            subprocess.run(['zstd','-qd','-c'], stdin=base, stdout=z.stdin, check=True)
            subprocess.run(['cpio','--quiet','-o','-H','newc','--owner=0:0'],
                           cwd=extra, input=(ENTRY+'\nscripts/ddk-persist\nscripts/ddk-shutdown\n').encode(),
                           stdout=z.stdin, check=True)
            z.stdin.close()
            if z.wait() != 0:
                raise RuntimeError("Zstd failed")

def make(work, out, name):
    original = out / "stock"
    subprocess.run(["xorriso","-osirrox","on","-indev",str(work / "debian.iso"),
                    "-extract",name,str(original)], check=True)
    unpacked = out / "uninit"
    subprocess.run(["unmkinitramfs",str(original),str(unpacked)], check=True)
    if (unpacked / "main" / ENTRY).exists():
        unpacked = unpacked / "main"
    dest = out / Path(name).name
    patch(original, dest, unpacked)
    return dest

def login(write):
    write('etc/NetworkManager/system-connections/ddk-ethernet.nmconnection',
          (PROJECT/'ddk-ethernet.nmconnection').read_text(),0o600)
    write('usr/local/lib/ddk-first-login',(PROJECT/'ddk-first-login').read_text(),0o755)
    write('etc/systemd/system/ddk-first-login.service',(PROJECT/'ddk-first-login.service').read_text())
    write('etc/systemd/system/lightdm.service.d/10-ddk.conf',
          '[Unit]\nRequires=ddk-first-login.service\nAfter=ddk-first-login.service\n')
