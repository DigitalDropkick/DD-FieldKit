// systemd hands off to /run/initramfs/shutdown after stopping userspace.
// Release the overlay itself before switching off the disk behind its upperdir.
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (getpid() != 1 || argc < 2 || access("/oldroot", F_OK) != 0) return 1;
    sync();
    if (umount2("/oldroot", 0) != 0) umount2("/oldroot", MNT_DETACH);
    sync();
    if (!strcmp(argv[1], "reboot") || !strcmp(argv[1], "kexec")) reboot(RB_AUTOBOOT);
    if (!strcmp(argv[1], "halt")) reboot(RB_HALT_SYSTEM);
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
