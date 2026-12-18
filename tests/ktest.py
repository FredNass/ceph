#!/usr/bin/env python3
"""
ktest.py: the immutable flag with the CephFS kernel client.

Needs the same file system mounted twice, as two clients: /mnt/k1 ("A") and
/mnt/k2 ("B", mounted with noshare). Run as root in the test guest.

Each line is one check: PASS, FAIL, or INFO for behaviour that is recorded and
not judged (what a kernel without the patches does, for instance).
"""
import ctypes
import errno
import fcntl
import mmap
import os
import signal
import stat
import struct
import subprocess
import sys
import time

A, B = "/mnt/k1", "/mnt/k2"
T = "immtest-%d" % os.getpid()
DA, DB = os.path.join(A, T), os.path.join(B, T)

FS_IOC_GETFLAGS = 0x80086601
FS_IOC_SETFLAGS = 0x40086602
FS_IMMUTABLE_FL = 0x10
FS_APPEND_FL = 0x20
FS_NOATIME_FL = 0x80
STATX_ATTR_IMMUTABLE = 0x10

failed = []


def report(name, state, detail=""):
    print("%-66s %-4s %s" % (name, state, detail), flush=True)
    if state == "FAIL":
        failed.append(name)


def check(name, cond, detail=""):
    report(name, "PASS" if cond else "FAIL", detail)


def err(fn, *args, **kwargs):
    """The errno name of fn(*args), or "ok"."""
    try:
        r = fn(*args, **kwargs)
        if fn is os.open:
            os.close(r)
        return "ok"
    except OSError as e:
        if e.errno == errno.EOPNOTSUPP:     # errorcode calls it ENOTSUP
            return "EOPNOTSUPP"
        return errno.errorcode.get(e.errno, str(e.errno))


class Timeout(Exception):
    pass


def timed(fn, *args, secs=20):
    """err(), or "TIMEOUT" when the call blocks for longer than secs."""
    def on_alarm(signum, frame):
        raise Timeout()
    old = signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(secs)
    try:
        return err(fn, *args)
    except Timeout:
        return "TIMEOUT"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def ioctl_flags(path, cmd, flags=0):
    fd = os.open(path, os.O_RDONLY)
    try:
        buf = fcntl.ioctl(fd, cmd, struct.pack("l", flags))
        return struct.unpack("l", buf)[0] & 0xffffffff
    finally:
        os.close(fd)


def getflags(path):
    return ioctl_flags(path, FS_IOC_GETFLAGS)


def setflags(path, flags):
    ioctl_flags(path, FS_IOC_SETFLAGS, flags)


def have_chattr():
    try:
        getflags(A)
        return True
    except OSError:
        return False


CHATTR = have_chattr()


def set_immutable(path, value=True):
    """With the ioctl where the kernel has it, with the vxattr otherwise."""
    if CHATTR:
        setflags(path, FS_IMMUTABLE_FL if value else 0)
    else:
        os.setxattr(path, "ceph.immutable", b"1" if value else b"0")


def is_immutable(path):
    return os.getxattr(path, "ceph.immutable") == b"1"


def statx_attributes(path):
    buf = ctypes.create_string_buffer(256)
    libc = ctypes.CDLL(None, use_errno=True)
    # statx(AT_FDCWD, path, 0, STATX_BASIC_STATS, buf)
    if libc.syscall(332, -100, path.encode(), 0, 0x7ff, buf):
        raise OSError(ctypes.get_errno(), "statx")
    attributes, = struct.unpack_from("Q", buf, 8)
    mask, = struct.unpack_from("Q", buf, 56)
    return attributes, mask


def write_file(path, data=b"data"):
    with open(path, "wb") as f:
        f.write(data)


def read_file(path):
    with open(path, "rb") as f:
        return f.read()


def dmesg():
    # a debug message without a newline only shows once another one follows
    with open("/dev/kmsg", "w") as f:
        f.write("ktest: mark\n")
    return subprocess.run(["dmesg"], capture_output=True, text=True).stdout


def dyndbg(what, on):
    if not os.path.exists("/sys/kernel/debug/dynamic_debug/control"):
        subprocess.run(["mount", "-t", "debugfs", "none", "/sys/kernel/debug"])
    try:
        with open("/sys/kernel/debug/dynamic_debug/control", "w") as f:
            f.write("%s %sp" % (what, "+" if on else "-"))
        return True
    except OSError:
        return False


def modifications(d, name="f"):
    """Every way to change the file d/name; d/other and d/name's xattr exist."""
    p = os.path.join(d, name)
    return [
        ("open O_WRONLY", lambda: err(os.open, p, os.O_WRONLY)),
        ("open O_RDWR", lambda: err(os.open, p, os.O_RDWR)),
        ("open O_WRONLY|O_APPEND", lambda: err(os.open, p, os.O_WRONLY | os.O_APPEND)),
        ("open O_WRONLY|O_TRUNC", lambda: err(os.open, p, os.O_WRONLY | os.O_TRUNC)),
        ("truncate", lambda: err(os.truncate, p, 0)),
        ("unlink", lambda: err(os.unlink, p)),
        ("rename from", lambda: err(os.rename, p, p + ".moved")),
        ("rename onto", lambda: err(os.rename, os.path.join(d, "other"), p)),
        ("link", lambda: err(os.link, p, p + ".link")),
        ("chmod", lambda: err(os.chmod, p, 0o600)),
        ("chown", lambda: err(os.chown, p, 1, 1)),
        ("utime", lambda: err(os.utime, p)),
        ("setxattr", lambda: err(os.setxattr, p, "user.new", b"x")),
        ("removexattr", lambda: err(os.removexattr, p, "user.pre")),
    ]


def test_basics():
    os.mkdir(os.path.join(DA, "t1"))
    a, b = os.path.join(DA, "t1"), os.path.join(DB, "t1")
    write_file(os.path.join(a, "f"))
    write_file(os.path.join(a, "other"))
    os.setxattr(os.path.join(a, "f"), "user.pre", b"x")

    if CHATTR:
        check("getflags: no flag on a new file", getflags(a + "/f") == 0)
        r = subprocess.run(["chattr", "+i", a + "/f"], capture_output=True, text=True)
        check("chattr +i", r.returncode == 0, r.stderr.strip())
        out = subprocess.run(["lsattr", a + "/f"], capture_output=True, text=True).stdout
        check("lsattr shows i on the client that set it", "i" in out.split()[0], out.strip())
        out = subprocess.run(["lsattr", b + "/f"], capture_output=True, text=True).stdout
        check("lsattr shows i on the other client", "i" in out.split()[0], out.strip())
        attrs, mask = statx_attributes(a + "/f")
        check("statx: STATX_ATTR_IMMUTABLE set and in the mask",
              attrs & STATX_ATTR_IMMUTABLE and mask & STATX_ATTR_IMMUTABLE,
              "attributes=%#x mask=%#x" % (attrs, mask))
        attrs, mask = statx_attributes(a + "/other")
        check("statx: STATX_ATTR_IMMUTABLE clear on another file",
              not attrs & STATX_ATTR_IMMUTABLE)
        check("setflags: the same flags again", err(setflags, a + "/f", FS_IMMUTABLE_FL) == "ok")
        check("setflags: append-only is not supported",
              err(setflags, a + "/other", FS_APPEND_FL) == "EOPNOTSUPP",
              err(setflags, a + "/other", FS_APPEND_FL))
        check("setflags: immutable with another flag is not supported",
              err(setflags, a + "/other", FS_IMMUTABLE_FL | FS_NOATIME_FL) == "EOPNOTSUPP")
        check("the refused flags did not set anything", not is_immutable(a + "/other"))
    else:
        report("FS_IOC_GETFLAGS", "INFO", "not implemented by this kernel: " + err(getflags, A))
        set_immutable(a + "/f")
    check("getxattr ceph.immutable is 1 on both clients",
          is_immutable(a + "/f") and is_immutable(b + "/f"))

    for client, d in (("A", a), ("B", b)):
        for what, fn in modifications(d):
            r = fn()
            check("immutable file, client %s: %s" % (client, what), r == "EPERM", r)
        check("immutable file, client %s: read" % client, read_file(d + "/f") == b"data")
    check("immutable file: still there, with its xattr",
          os.getxattr(b + "/f", "user.pre") == b"x" and os.stat(b + "/f").st_nlink == 1)

    # cleared by B: A must not keep refusing
    set_immutable(b + "/f", False)
    r = err(os.open, a + "/f", os.O_WRONLY)
    check("cleared by B: A opens for write at once", r == "ok", r)
    if CHATTR:
        check("cleared by B: getflags on A is 0", getflags(a + "/f") == 0)
    for what, fn in modifications(a):
        if what in ("unlink", "rename from", "rename onto"):
            continue
        r = fn()
        check("cleared by B, client A: %s" % what, r == "ok", r)
    check("cleared by B, client A: unlink", err(os.unlink, a + "/f") == "ok")


def test_open_fd():
    """A file that is open for write when it becomes immutable."""
    os.mkdir(os.path.join(DA, "t2"))
    a, b = os.path.join(DA, "t2", "f"), os.path.join(DB, "t2", "f")
    fd = os.open(a, os.O_RDWR | os.O_CREAT, 0o644)
    os.write(fd, b"before")              # buffered: A holds Fw and Fb
    r = timed(set_immutable, b)
    check("open fd: B sets the flag while A has dirty data", r == "ok", r)
    check("open fd: what A wrote before is there", read_file(b) == b"before", repr(read_file(b)))
    r = timed(os.write, fd, b"after")
    kind = "PASS" if r == "EPERM" else ("INFO" if not CHATTR else "FAIL")
    report("open fd: write fails with EPERM, does not block", kind, r)
    if r == "TIMEOUT":
        report("open fd: (a kernel without the patches waits for the cap)", "INFO")
    r = timed(os.ftruncate, fd, 0)
    check("open fd: ftruncate fails with EPERM", r == "EPERM", r)
    r = timed(os.posix_fallocate, fd, 0, 8192)
    report("open fd: fallocate fails with EPERM",
           "PASS" if r == "EPERM" else ("INFO" if not CHATTR else "FAIL"), r)
    check("open fd: fsync works", timed(os.fsync, fd) == "ok")
    check("open fd: read works", os.pread(fd, 6, 0) == b"before")
    check("open fd: content unchanged", read_file(b) == b"before", repr(read_file(b)))
    set_immutable(b, False)
    r = timed(os.write, fd, b"after")
    check("open fd: write works again once B cleared the flag", r == "ok", r)
    os.close(fd)
    check("open fd: final content", read_file(b) == b"beforeafter", repr(read_file(b)))


def test_mmap():
    """A shared writable mapping of a file that becomes immutable."""
    os.mkdir(os.path.join(DA, "t3"))
    a, b = os.path.join(DA, "t3", "f"), os.path.join(DB, "t3", "f")
    write_file(a, b"0" * 4096)
    to_child_r, to_child_w = os.pipe()
    to_parent_r, to_parent_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            fd = os.open(a, os.O_RDWR)
            m = mmap.mmap(fd, 4096)
            m[0:1] = b"1"                   # the page is now writable and dirty
            os.write(to_parent_w, b"x")
            os.read(to_child_r, 1)          # the file is immutable from here on
            m[1:2] = b"2"
            os._exit(0)
        except BaseException:
            os._exit(99)
    os.read(to_parent_r, 1)
    r = timed(set_immutable, b)
    check("mmap: B sets the flag while A has a dirty mapping", r == "ok", r)
    os.write(to_child_w, b"x")
    status = None
    for _ in range(200):
        p, st = os.waitpid(pid, os.WNOHANG)
        if p:
            status = st
            break
        time.sleep(0.1)
    if status is None:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        report("mmap: the write fault fails, does not block",
               "INFO" if not CHATTR else "FAIL", "blocked")
    else:
        sig = os.WTERMSIG(status) if os.WIFSIGNALED(status) else 0
        report("mmap: write to the mapping gets SIGBUS",
               "PASS" if sig == signal.SIGBUS else ("INFO" if not CHATTR else "FAIL"),
               "status %#x" % status)
    data = read_file(b)[:2]
    check("mmap: only the write that came before the flag is in the file",
          data == b"10", repr(data))
    set_immutable(b, False)


def test_async_unlink():
    """unlink() of an immutable file, in a directory where A unlinks asynchronously."""
    d, links = os.path.join(DA, "t4"), os.path.join(DA, "t4-links")
    os.mkdir(d)
    os.mkdir(links)
    # mknod is a request to the MDS, whose reply tells A that the name is the
    # primary link of the inode: A does not unlink asynchronously otherwise
    for n in ("plain1", "plain2", "v1", "v2", "v3"):
        os.mknod(os.path.join(d, n), 0o644 | stat.S_IFREG)
    os.link(os.path.join(d, "v1"), os.path.join(links, "v1"))

    def async_unlinks():
        return dmesg().count("async unlink on")

    dbg = dyndbg("func ceph_unlink", True)
    # the MDS lets the client unlink asynchronously after a first unlink
    os.unlink(os.path.join(d, "plain1"))
    time.sleep(0.5)
    os.unlink(os.path.join(d, "plain2"))
    time.sleep(0.2)
    report("async unlink: A unlinks asynchronously in this directory", "INFO",
           "yes" if async_unlinks() else ("no" if dbg else "unknown (no dynamic debug)"))

    # A does not hold As on v1: B just took it away to set the flag. B uses
    # another name of the file, to leave the directory to A.
    set_immutable(os.path.join(DB, "t4-links", "v1"))
    r = err(os.unlink, os.path.join(d, "v1"))
    report("async unlink: immutable file, A without the auth caps",
           "PASS" if r == "EPERM" else ("INFO" if not CHATTR else "FAIL"), r)
    # A holds As on v2 and knows about the flag
    set_immutable(os.path.join(d, "v2"))
    os.stat(os.path.join(d, "v2"))
    r = err(os.unlink, os.path.join(d, "v2"))
    report("async unlink: immutable file, A with the auth caps",
           "PASS" if r == "EPERM" else ("INFO" if not CHATTR else "FAIL"), r)
    time.sleep(1)
    before = async_unlinks()
    os.unlink(os.path.join(d, "v3"))
    time.sleep(0.5)
    report("async unlink: ... and A still unlinks other files asynchronously", "INFO",
           "yes" if async_unlinks() > before else "no")
    dyndbg("func ceph_unlink", False)
    log = dmesg()
    report("async unlink: no failed asynchronous unlink in the kernel log",
           "PASS" if "failure path=" not in log else ("INFO" if not CHATTR else "FAIL"),
           "; ".join(line.split("]: ")[-1] for line in log.split("\n") if "failure path=" in line))
    names_a = sorted(os.listdir(d))
    report("async unlink: both files are still there for A",
           "PASS" if names_a == ["v1", "v2"] else ("INFO" if not CHATTR else "FAIL"), str(names_a))
    names_b = sorted(os.listdir(os.path.join(DB, "t4")))
    check("async unlink: both files are still there for B", names_b == ["v1", "v2"], str(names_b))
    for n in ("v1", "v2"):
        set_immutable(os.path.join(DB, "t4", n), False)


def test_dir():
    """An immutable directory: its entries are fixed, not what they hold."""
    a, b = os.path.join(DA, "t5"), os.path.join(DB, "t5")
    os.mkdir(a)
    write_file(a + "/child")
    os.mkdir(a + "/sub")
    write_file(a + "/sub/deep")
    os.mkdir(a + "/empty")
    write_file(os.path.join(DA, "outside"))
    for i in range(4):                    # A creates here, asynchronously if it can
        write_file(a + "/pre%d" % i)
    r = timed(set_immutable, b)
    check("dir: B sets the flag on a directory A creates in", r == "ok", r)
    if CHATTR:
        check("dir: getflags on A", getflags(a) & FS_IMMUTABLE_FL)
    for client, d in (("A", a), ("B", b)):
        outside = os.path.join(os.path.dirname(d), "outside")
        ops = [
            ("create", lambda: err(os.open, d + "/new", os.O_WRONLY | os.O_CREAT, 0o644)),
            ("mkdir", lambda: err(os.mkdir, d + "/newdir")),
            ("symlink", lambda: err(os.symlink, "x", d + "/sym")),
            ("mknod", lambda: err(os.mkfifo, d + "/fifo")),
            ("unlink", lambda: err(os.unlink, d + "/child")),
            ("rmdir", lambda: err(os.rmdir, d + "/empty")),
            ("rename inside", lambda: err(os.rename, d + "/child", d + "/child2")),
            ("rename out", lambda: err(os.rename, d + "/child", outside + ".in")),
            ("rename in", lambda: err(os.rename, outside, d + "/outside")),
            ("link in", lambda: err(os.link, outside, d + "/hard")),
            ("chmod", lambda: err(os.chmod, d, 0o700)),
            ("setxattr", lambda: err(os.setxattr, d, "user.x", b"x")),
        ]
        for what, fn in ops:
            r = fn()
            check("immutable dir, client %s: %s" % (client, what), r == "EPERM", r)
        r = err(os.rmdir, d)
        check("immutable dir, client %s: rmdir of the directory" % client,
              r in ("EPERM", "ENOTEMPTY"), r)
        check("immutable dir, client %s: write to an existing file" % client,
              err(write_file, d + "/child", b"new") == "ok")
        check("immutable dir, client %s: create in a subdirectory" % client,
              err(write_file, d + "/sub/more-" + client) == "ok")
    names = sorted(os.listdir(b))
    check("immutable dir: entries unchanged",
          names == ["child", "empty", "pre0", "pre1", "pre2", "pre3", "sub"], str(names))
    set_immutable(a, False)
    check("dir: create works on B once A cleared the flag", err(write_file, b + "/new") == "ok")

    # a directory that only A uses, and where it creates asynchronously if it can
    own = os.path.join(DA, "t5-own")
    os.mkdir(own)
    for i in range(4):
        write_file(own + "/pre%d" % i)
    set_immutable(own)
    r = err(os.open, own + "/new", os.O_WRONLY | os.O_CREAT, 0o644)
    check("dir: A sets the flag on a directory it creates in, then creates", r == "EPERM", r)
    r = err(os.unlink, own + "/pre0")
    check("dir: ... and unlinks", r == "EPERM", r)
    set_immutable(own, False)
    check("dir: ... and creates once the flag is cleared", err(write_file, own + "/new") == "ok")


def test_permissions():
    """Who may change the flag."""
    d = os.path.join(DA, "t6")
    os.mkdir(d)
    os.chmod(d, 0o777)
    f = os.path.join(d, "f")
    write_file(f)
    os.chown(f, 1000, 1000)

    def as_user(fn, *args):
        pid = os.fork()
        if pid == 0:
            try:
                os.setgroups([])
                os.setgid(1000)
                os.setuid(1000)
                fn(*args)
                os._exit(0)
            except OSError as e:
                os._exit(e.errno if e.errno < 99 else 99)
            except BaseException:
                os._exit(99)
        st = os.waitpid(pid, 0)[1]
        code = os.WEXITSTATUS(st)
        return "ok" if code == 0 else errno.errorcode.get(code, str(code))

    if CHATTR:
        r = as_user(setflags, f, FS_IMMUTABLE_FL)
        check("permissions: the owner, not root, cannot chattr +i", r == "EPERM", r)
    r = as_user(os.setxattr, f, "ceph.immutable", b"1")
    check("permissions: the owner, not root, cannot set the vxattr", r == "EPERM", r)
    check("permissions: the flag is still clear", not is_immutable(f))
    set_immutable(f)
    if CHATTR:
        r = as_user(setflags, f, 0)
        check("permissions: the owner, not root, cannot chattr -i", r == "EPERM", r)
    r = as_user(os.setxattr, f, "ceph.immutable", b"0")
    check("permissions: the owner, not root, cannot clear the vxattr", r == "EPERM", r)
    r = as_user(os.removexattr, f, "ceph.immutable")
    check("permissions: the owner, not root, cannot remove the vxattr", r == "EPERM", r)
    check("permissions: the flag is still set", is_immutable(f))

    # root without CAP_LINUX_IMMUTABLE, as in a container
    code = ("import os,sys\n"
            "try:\n"
            "    os.setxattr(sys.argv[1], 'ceph.immutable', b'0')\n"
            "    print('ok')\n"
            "except OSError as e:\n"
            "    import errno; print(errno.errorcode[e.errno])\n")
    r = subprocess.run(["setpriv", "--bounding-set", "-linux_immutable",
                        "--inh-caps", "-linux_immutable",
                        "python3", "-c", code, f], capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    report("permissions: root without CAP_LINUX_IMMUTABLE, vxattr",
           "PASS" if out == "EPERM" else ("INFO" if not CHATTR else "FAIL"), out)
    if CHATTR:
        code = code.replace("os.setxattr(sys.argv[1], 'ceph.immutable', b'0')",
                            "import fcntl,struct; fd=os.open(sys.argv[1],0); "
                            "fcntl.ioctl(fd, 0x40086602, struct.pack('l', 0))")
        r = subprocess.run(["setpriv", "--bounding-set", "-linux_immutable",
                            "--inh-caps", "-linux_immutable",
                            "python3", "-c", code, f], capture_output=True, text=True)
        out = (r.stdout + r.stderr).strip()
        check("permissions: root without CAP_LINUX_IMMUTABLE, chattr -i", out == "EPERM", out)
    if is_immutable(f):
        set_immutable(f, False)


def test_other_types_and_snapshots():
    d = os.path.join(DA, "t7")
    os.mkdir(d)
    write_file(d + "/f")
    os.symlink("f", d + "/sym")
    os.mkfifo(d + "/fifo")
    r = err(os.setxattr, d + "/sym", "ceph.immutable", b"1", follow_symlinks=False)
    check("types: a symlink cannot be immutable", r in ("EINVAL", "EPERM", "EOPNOTSUPP"), r)
    r = err(os.setxattr, d + "/fifo", "ceph.immutable", b"1")
    check("types: a fifo cannot be immutable", r in ("EINVAL", "EPERM", "EOPNOTSUPP"), r)
    r = err(os.setxattr, d + "/f", "ceph.immutable", b"maybe")
    check("types: the value must be a boolean", r == "EINVAL", r)

    set_immutable(d + "/f")
    set_immutable(d)
    r = err(os.mkdir, d + "/.snap/s1")
    check("snapshots: a snapshot of an immutable directory can be taken", r == "ok", r)
    if r == "ok":
        check("snapshots: the file is immutable in the snapshot",
              is_immutable(d + "/.snap/s1/f"))
        set_immutable(d + "/f", False)
        check("snapshots: ... and stays so once cleared in the head",
              is_immutable(d + "/.snap/s1/f") and not is_immutable(d + "/f"))
        r = err(os.setxattr, d + "/.snap/s1/f", "ceph.immutable", b"0")
        check("snapshots: the flag cannot be changed in a snapshot", r == "EROFS", r)
        r = err(os.rmdir, d + "/.snap/s1")
        check("snapshots: the snapshot can be removed", r == "ok", r)
    set_immutable(d, False)
    if is_immutable(d + "/f"):
        set_immutable(d + "/f", False)


def test_stress(secs=20):
    """B flips the flag of a file and of a directory while A works on them."""
    a, b = os.path.join(DA, "t8"), os.path.join(DB, "t8")
    os.mkdir(a)
    write_file(a + "/f", b"")
    os.mkdir(a + "/d")
    end = time.time() + secs
    r, w = os.pipe()
    pids = []
    for worker in range(4):
        pid = os.fork()
        if pid == 0:
            os.close(r)
            bad, n, eperm = set(), 0, 0
            i = 0
            while time.time() < end:
                i += 1
                name = a + "/d/w%d-%d" % (worker, i % 8)
                for fn, args in ((os.open, (a + "/f", os.O_WRONLY | os.O_APPEND)),
                                 (write_file, (name,)),
                                 (os.rename, (name, name + ".r")),
                                 (os.unlink, (name + ".r",)),
                                 (os.unlink, (name,)),
                                 (os.truncate, (a + "/f", i % 4096))):
                    e = err(fn, *args)
                    n += 1
                    if e == "EPERM":
                        eperm += 1
                    elif e not in ("ok", "ENOENT"):
                        bad.add(e)
            os.write(w, ("%d %d %s\n" % (n, eperm, ",".join(sorted(bad)))).encode())
            os._exit(0)
        pids.append(pid)
    os.close(w)
    flips = 0
    while time.time() < end:
        for p in (b + "/f", b + "/d"):
            set_immutable(p, flips % 2 == 0)
        flips += 1
        time.sleep(0.01)
    for p in (b + "/f", b + "/d"):
        set_immutable(p, False)
    stuck = 0
    for pid in pids:
        for _ in range(600):
            p, st = os.waitpid(pid, os.WNOHANG)
            if p:
                break
            time.sleep(0.1)
        else:
            stuck += 1
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    lines = os.read(r, 65536).decode().split("\n")
    n = sum(int(line.split()[0]) for line in lines if line)
    eperm = sum(int(line.split()[1]) for line in lines if line)
    bad = sorted(set(",".join(line.split()[2:]) for line in lines if line) - {""})
    check("stress: no worker is stuck", stuck == 0, "%d stuck" % stuck)
    check("stress: the only error is EPERM", not bad,
          "%d flips, %d calls, %d EPERM, other errors: %s" % (flips, n, eperm, bad or "none"))
    time.sleep(1)
    names_a, names_b = sorted(os.listdir(a + "/d")), sorted(os.listdir(b + "/d"))
    check("stress: A and B see the same directory", names_a == names_b,
          "%d and %d entries" % (len(names_a), len(names_b)))
    check("stress: A and B see the same file size",
          os.stat(a + "/f").st_size == os.stat(b + "/f").st_size)
    check("stress: A can write again", err(write_file, a + "/f", b"end") == "ok")


def main():
    print("##### %s, FS_IOC_GETFLAGS %s" % (os.uname().release,
                                           "supported" if CHATTR else "not supported"))
    subprocess.run(["dmesg", "-C"])
    os.mkdir(DA)
    tests = [test_basics, test_open_fd, test_mmap, test_async_unlink, test_dir,
             test_permissions, test_other_types_and_snapshots, test_stress]
    only = sys.argv[1:]
    for t in tests:
        if only and t.__name__ not in only:
            continue
        try:
            t()
        except Exception as e:
            report(t.__name__, "FAIL", "exception: %r" % e)
    log = dmesg()
    bad = [line for line in log.split("\n")
           if any(k in line for k in ("WARNING", "BUG", "KASAN", "lockdep", "Call Trace",
                                      "possible circular", "sleeping function",
                                      "failure path="))]
    report("kernel log: no warning, no failed asynchronous operation",
           "PASS" if not bad else ("INFO" if not CHATTR else "FAIL"), "; ".join(bad[:3]))
    subprocess.run(["rm", "-rf", DA])
    print("##### %d failed%s" % (len(failed), ": " + ", ".join(failed) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
