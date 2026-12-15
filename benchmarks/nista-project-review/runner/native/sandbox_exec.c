/* Confinement for the native DSH sandbox runner, not an agent tool. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

static void fatal(const char *s) { perror(s); exit(125); }
static void allow_path(int ruleset, const char *path, unsigned long long rights) {
    int fd = open(path, O_PATH | O_CLOEXEC);
    if (fd < 0) fatal(path);
    struct stat st;
    if (fstat(fd, &st)) fatal("fstat");
    if (!S_ISDIR(st.st_mode)) rights &= LANDLOCK_ACCESS_FS_READ_FILE |
        LANDLOCK_ACCESS_FS_WRITE_FILE | LANDLOCK_ACCESS_FS_EXECUTE;
    struct landlock_path_beneath_attr rule = {.allowed_access = rights, .parent_fd = fd};
    if (syscall(__NR_landlock_add_rule, ruleset, LANDLOCK_RULE_PATH_BENEATH, &rule, 0)) fatal("landlock_add_rule");
    close(fd);
}

int main(int argc, char **argv) {
    /* DSH appends bwrap-compatible policy args; accept only its known contract. */
    int command = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--")) { command = i + 1; break; }
        if (!strcmp(argv[i], "--ro-bind")) {
            if (i + 2 >= argc || strcmp(argv[i+1], "/") || strcmp(argv[i+2], "/")) return 125;
            i += 2;
        } else if (!strcmp(argv[i], "--bind")) {
            if (i + 2 >= argc || strcmp(argv[i+1], "/work") || strcmp(argv[i+2], "/work")) return 125;
            i += 2;
        } else if (!strcmp(argv[i], "--dev") || !strcmp(argv[i], "--proc") || !strcmp(argv[i], "--tmpfs")) {
            if (++i >= argc) return 125;
            if (strcmp(argv[i], "/dev") && strcmp(argv[i], "/proc") && strcmp(argv[i], "/tmp")) return 125;
        } else if (strcmp(argv[i], "--unshare-pid") && strcmp(argv[i], "--die-with-parent")) return 125;
    }
    if (!command || command >= argc) return 125;
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) fatal("no_new_privs");
    int abi = syscall(__NR_landlock_create_ruleset, NULL, 0, LANDLOCK_CREATE_RULESET_VERSION);
    if (abi < 3) { fputs("Landlock ABI >=3 required\n", stderr); return 125; }
    unsigned long long read = LANDLOCK_ACCESS_FS_EXECUTE | LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_READ_DIR;
    unsigned long long all = (1ULL << 15) - 1;
    struct landlock_ruleset_attr attr = {.handled_access_fs = all};
    int rs = syscall(__NR_landlock_create_ruleset, &attr, sizeof(attr), 0);
    if (rs < 0) fatal("landlock_create_ruleset");
    const char *ro[] = {"/usr", "/bin", "/lib", "/lib64", "/runtime", "/etc/ld.so.cache", "/etc/ssl/openssl.cnf", NULL};
    for (int i=0; ro[i]; i++) if (!access(ro[i], F_OK)) allow_path(rs, ro[i], read);
    allow_path(rs, "/work", all);
    allow_path(rs, "/tmp", all);
    allow_path(rs, "/dev/null", LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_WRITE_FILE);
    allow_path(rs, "/dev/urandom", LANDLOCK_ACCESS_FS_READ_FILE);
    if (syscall(__NR_landlock_restrict_self, rs, 0)) fatal("landlock_restrict_self");
    close(rs);
    /* All network families, including the provider's local Unix socket, are denied. */
    struct sock_filter filter[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
        BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, 0x40000000, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_socket, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_connect, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_ptrace, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)
    };
    struct sock_fprog program = {.len = sizeof(filter)/sizeof(filter[0]), .filter = filter};
    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program)) fatal("seccomp");
    const char *ptc = getenv("DSH_PTC_RUNTIME_NODE");
    int native_ptc = ptc && !strcmp(ptc, "1");
    const char *control = getenv("DSH_SUBPROCESS_CONTROL");
    int native_control = control && !strcmp(control, "pipe");
    clearenv();
    setenv("PATH", "/usr/local/bin:/usr/bin:/bin", 1);
    setenv("HOME", "/work", 1);
    setenv("LANG", "C.UTF-8", 1);
    setenv("TMPDIR", "/tmp", 1);
    if (native_ptc) {
        setenv("DSH_PTC_RUNTIME_NODE", "1", 1);
        setenv("NODE_OPTIONS", "--max-old-space-size=512", 1);
    }
    if (native_control) setenv("DSH_SUBPROCESS_CONTROL", "pipe", 1);
    execvp(argv[command], argv + command);
    fatal("execvp");
}
