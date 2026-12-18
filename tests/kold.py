#!/usr/bin/env python3
"""
kold.py: an immutable file seen by a kernel client that does not know the flag.

Needs the same file system mounted twice: /mnt/k1 ("A") and /mnt/k2 ("B").
PASS/FAIL lines are what the MDS guarantees whatever the client; INFO lines
record what this client does.
"""
import errno
import os
import signal
import subprocess
import sys
import time

A, B = "/mnt/k1", "/mnt/k2"
D = "oldtest-%d-%d" % (os.getpid(), int(time.time()))
failed = []


def report(name, state, detail=""):
    print("%-68s %-4s %s" % (name, state, detail), flush=True)
    if state == "FAIL":
        failed.append(name)


def check(name, got, want):
    report(name, "PASS" if got == want else "FAIL", str(got))


def err(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
        return "ok"
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def blocked_writer(fd, data):
    """Fork a child that writes to fd; it exits with 0 or with the errno."""
    pid = os.fork()
    if pid == 0:
        try:
            os.write(fd, data)
            os._exit(0)
        except OSError as e:
            os._exit(e.errno)
    return pid


def wait_child(pid, secs):
    """Exit status of the child, or None if it is still there after secs."""
    end = time.time() + secs
    while time.time() < end:
        p, status = os.waitpid(pid, os.WNOHANG)
        if p:
            return status
        time.sleep(0.2)
    return None


def main():
    os.mkdir(os.path.join(A, D))
    fa, fb = os.path.join(A, D, "f"), os.path.join(B, D, "f")
    with open(fa, "w") as f:
        f.write("data")
    os.setxattr(fa, "user.test", b"x")

    report("kernel", "INFO", os.uname().release)
    p = subprocess.run(["lsattr", fa], capture_output=True, text=True)
    report("lsattr", "INFO", (p.stdout + p.stderr).strip()[-60:])

    fd = os.open(fa, os.O_WRONLY | os.O_APPEND)     # open before the flag
    os.write(fd, b"+before")
    check("B sets the flag with setxattr", err(os.setxattr, fb, "ceph.immutable", b"1"), "ok")
    check("A reads the flag", os.getxattr(fa, "ceph.immutable"), b"1")
    check("A reads what it wrote before the flag", open(fa).read(), "data+before")

    for name, fn, args in (
            ("chmod", os.chmod, (fa, 0o600)),
            ("chown", os.chown, (fa, 1, 1)),
            ("truncate", os.truncate, (fa, 0)),
            ("utime", os.utime, (fa, (1, 1))),
            ("setxattr", os.setxattr, (fa, "user.test", b"y")),
            ("removexattr", os.removexattr, (fa, "user.test")),
            ("link", os.link, (fa, fa + ".link")),
            ("rename", os.rename, (fa, fa + ".moved")),
            ("unlink", os.unlink, (fa,))):
        check("A: %s" % name, err(fn, *args), "EPERM")

    r = err(os.open, fa, os.O_WRONLY)
    report("A: open for write", "INFO", r + (" (local open: the MDS is not asked)" if r == "ok" else ""))

    # a write on the fd that was open before the flag waits for the caps
    expected = "data+before"
    pid = blocked_writer(fd, b"+after")
    status = wait_child(pid, 5)
    report("A: write on the fd open before the flag", "INFO",
           "still waiting after 5 s" if status is None else "exit status %d" % status)
    first = None
    if status is None:
        os.kill(pid, signal.SIGTERM)
        status = wait_child(pid, 10)
        if status is None:
            report("A: SIGTERM to the waiting writer", "INFO", "still waiting after 10 s")
            first = pid
            expected += "+after"        # it will write once the flag is cleared
        else:
            report("A: SIGTERM to the waiting writer", "INFO",
                   "killed" if os.WIFSIGNALED(status) else "exit status %d" % status)
    check("B: nothing was written", open(fb).read(), "data+before")

    # ... until the flag is cleared
    pid = blocked_writer(fd, b"+after")
    status = wait_child(pid, 3)
    check("B clears the flag", err(os.setxattr, fb, "ceph.immutable", b"0"), "ok")
    if status is None:
        status = wait_child(pid, 30)
        check("A: the waiting write completes once the flag is cleared", status, 0)
        expected += "+after"
    else:
        report("A: second write did not wait", "INFO", "exit status %d" % status)
    if first:
        status = wait_child(first, 30)
        check("A: the first writer is gone once the flag is cleared", status is not None, True)
    os.close(fd)
    check("B: what was written", open(fb).read(), expected)
    check("A: unlink once the flag is cleared", err(os.unlink, fa), "ok")
    os.rmdir(os.path.join(A, D))

    print("##### %d failed%s" % (len(failed), ": " + "; ".join(failed) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
