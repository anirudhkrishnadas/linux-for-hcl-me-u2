// jail: runs a helper program (ffmpeg, ffprobe) that touches the internet or an unknown file as an ordinary
// user who cannot see the SD card, the tablet's devices or private files.
//
// Use:     jail PROGRAM ARGUMENTS...      started as root by media.py and hw.py
// Result:  the exit code of PROGRAM; 126 when the jail could not be closed (PROGRAM is then not started),
//          127 when PROGRAM was not found.
//
// The helper gets its media file as an open file on stdin, because it cannot open files on the card.
// The kernel (2.6.34) is too old for user namespaces and seccomp filters, so this uses what it has: a mount
// namespace, a user of its own, resource limits and no capabilities.
#define _GNU_SOURCE
#include <sched.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <grp.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/sysmacros.h>

// Every step must work: if one fails, say which one and do not start the helper.
#define TRY(x) if(x){perror("jail: " #x);return 126;}

int main(int n, char **v) {
    if (n < 2)
        return 126;
    int ID = 3992; // an ordinary user that nothing else on the system uses
    struct rlimit r = {0, 0}, np = {90, 90};
    gid_t inet = 3003; // this kernel only gives the internet to group 3003
    setenv("HOME", "/tmp/home", 1);

    // A private list of mounts: what is taken away here stays there for everybody else.
    TRY(unshare(CLONE_NEWNS))
    // newer kernels share mounts: without this the changes below would reach the whole system
    TRY(mount(0, "/", 0, MS_REC | MS_PRIVATE, 0))

    // Take away the SD card and a system update that is just being made, and check that they are gone:
    // the empty folder must then lie on the same device as the root.
    umount2("/sd", MNT_DETACH);
    umount2("/mnt/new", MNT_DETACH);
    struct stat a, b;
    TRY(stat("/sd", &a))
    TRY(stat("/", &b))
    if (a.st_dev != b.st_dev) {
        fprintf(stderr, "jail: card still visible\n");
        return 126;
    }
    if (!stat("/mnt/new", &a) && a.st_dev != b.st_dev) {
        fprintf(stderr, "jail: update still visible\n");
        return 126;
    }

    // An empty /run hides the control sockets of other programs.
    TRY(mount("none", "/run", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC | MS_RDONLY, "size=4k,mode=755"))

    // A /tmp of its own, gone when the helper ends.
    umask(0);
    TRY(mount("none", "/tmp", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, "size=240m,mode=1777"))
    TRY(mkdir("/tmp/home", 0700))
    TRY(lchown("/tmp/home", ID, ID))

    // A /dev with four harmless devices only.
    TRY(mount("none", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "size=64k,mode=755"))
    umask(0);
    mknod("/dev/null", S_IFCHR | 0666, makedev(1, 3));
    mknod("/dev/zero", S_IFCHR | 0666, makedev(1, 5));
    mknod("/dev/urandom", S_IFCHR | 0444, makedev(1, 9));
    mknod("/dev/random", S_IFCHR | 0444, makedev(1, 9)); // also number 9, so it never blocks

    // An empty /sys: no hardware switches.
    TRY(mount("none", "/sys", "tmpfs", MS_NOSUID | MS_NODEV | MS_RDONLY, "size=4k"))
    umask(077);

    // No core dumps, at most 90 processes, and no capability can ever come back.
    setrlimit(RLIMIT_CORE, &r);
    setrlimit(RLIMIT_NPROC, &np);
    for (int c = 0; c < 40; c++)
        prctl(PR_CAPBSET_DROP, c, 0, 0, 0);

    // Stop being root: groups first, the user last. Then check that there is no way back.
    TRY(setgroups(1, &inet))
    TRY(setresgid(ID, ID, ID))
    TRY(setresuid(ID, ID, ID))
    if (!setuid(0))
        return 126;

    execvp(v[1], v + 1);
    perror("jail");
    return 127;
}
