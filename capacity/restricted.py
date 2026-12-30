"""Experimental finite worker for a reviewed Linux ARM64 Python base with libseccomp."""
import ctypes
import errno
import os
import socket
import sys

from . import study
from .__main__ import main as study_main

# The controller is responsible for immutable images, no host mounts, capability
# removal, a private network namespace and resource limits before this code runs.
ALLOW = """read write close lseek fstat newfstatat ioctl readv writev
brk mmap mprotect munmap mremap madvise futex
rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack
getpid gettid getuid geteuid getgid getegid clock_gettime gettimeofday
sched_yield getrandom exit exit_group""".split()
SCMP_ACT_ALLOW = 0x7fff0000
SCMP_ACT_ERRNO = 0x00050000


def check(ok):
    if not ok:
        raise RuntimeError("worker restrictions unavailable")


def load():
    # No architecture-specific syscall numbers. Fail closed on missing rules.
    lib = ctypes.CDLL("libseccomp.so.2")
    ptr, u32, number = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
    lib.seccomp_init.argtypes, lib.seccomp_init.restype = [u32], ptr
    lib.seccomp_release.argtypes, lib.seccomp_release.restype = [ptr], None
    lib.seccomp_load.argtypes, lib.seccomp_load.restype = [ptr], number
    lib.seccomp_rule_add.argtypes = [ptr, u32, number, ctypes.c_uint]
    lib.seccomp_rule_add.restype = number
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = number
    ctx = lib.seccomp_init(SCMP_ACT_ERRNO | errno.EPERM)
    check(ctx)
    try:
        for name in ALLOW:
            nr = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
            check(nr >= 0 and lib.seccomp_rule_add(ctx, SCMP_ACT_ALLOW, nr, 0) == 0)
        check(lib.seccomp_load(ctx) == 0)
    finally:
        lib.seccomp_release(ctx)


def enforce():
    check(sys.platform == "linux" and os.uname().machine == "aarch64")
    check(os.getuid() == os.getgid() == 65532 and os.statvfs("/").f_flag & os.ST_RDONLY)
    check(os.listdir("/sys/class/net") == ["lo"] and len(os.listdir("/proc/self/task")) == 1)
    # Open the status descriptor first. The filter forbids opening new files.
    with open("/proc/self/status", encoding="ascii") as status:
        load()
        fields = dict(line.split(":", 1) for line in status if ":" in line)
    check(fields["NoNewPrivs"].strip() == "1" and fields["Seccomp"].strip() == "2")
    check(all(int(fields[k], 16) == 0 for k in ("CapBnd", "CapEff", "CapPrm", "CapAmb")))
    try:
        pair = socket.socketpair()
    except OSError as exc:
        check(exc.errno == errno.EPERM)
    else:
        for end in pair:
            end.close()
        check(False)
    return {"no_new_privs": True, "seccomp_mode": 2, "socketpair": "denied",
            "scope": "worker-process", "runtime_qualified": False}


def main():
    try:
        check(sys.argv[1:2] == ["study"] or sys.argv[1:] == ["controls"])
        # Prepare the argument parser's standard library helpers before openat is denied.
        import gettext
        import shutil
        gettext.gettext("usage: ")
        shutil.get_terminal_size()
        report = enforce()
        if sys.argv[1:] == ["controls"]:
            sys.stdout.buffer.write(study.encoded(report) + b"\n")
            return 0
        return study_main()
    except (OSError, KeyError, RuntimeError, AttributeError, ImportError):
        print("Withheld restricted-worker", file=sys.stderr)
        return 3
