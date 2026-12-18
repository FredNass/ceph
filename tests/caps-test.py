#!/usr/bin/env python3
"""
caps-test.py: who may change the immutable flag, by MDS caps and uid.

Runs in cephimm-vstart as root, against the vstart cluster. Clients are
libcephfs mounts; "uid 1000" cases run in a child process that drops root.
"""
import errno
import os
import subprocess
import sys

import cephfs

CONF = "/ceph/build/ceph.conf"
failed = []


def check(name, got, want):
    ok = got in want if isinstance(want, tuple) else got == want
    print("%-74s %s %s" % (name, "PASS" if ok else "FAIL", got), flush=True)
    if not ok:
        failed.append(name)


def ceph(*args):
    return subprocess.run(["/ceph/build/bin/ceph", "-c", CONF] + list(args),
                          capture_output=True, text=True).stdout


def mount(auth_id, root=None):
    fs = cephfs.LibCephFS(conffile=CONF, auth_id=auth_id)
    fs.mount(mount_root=root)
    return fs


def err(fn, *args):
    try:
        fn(*args)
        return "ok"
    except cephfs.Error as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def as_uid(uid, auth_id, op, path, *args):
    """Run one libcephfs call as another uid, in a process of its own."""
    code = ("import cephfs, errno, sys\n"
            "fs = cephfs.LibCephFS(conffile=%r, auth_id=%r); fs.mount()\n"
            "try:\n"
            "    fs.%s(*%r); print('ok')\n"
            "except cephfs.Error as e:\n"
            "    print(errno.errorcode.get(e.errno, str(e.errno)))\n"
            "fs.shutdown()\n" % (CONF, auth_id, op, (path,) + args))
    r = subprocess.run(["setpriv", "--reuid", str(uid), "--regid", str(uid), "--clear-groups",
                        sys.executable, "-c", code], capture_output=True, text=True)
    out = [l for l in r.stdout.split("\n") if l]
    return out[-1] if out else "no output: " + r.stderr[-200:]


def main():
    fsname = [l.split()[1].rstrip(",") for l in ceph("fs", "ls").split("\n") if l][0]
    osd = "allow rw tag cephfs data=%s" % fsname
    clients = {
        "c_nop": "allow rw",                      # no 'p'
        "c_rsq": "allow rwp root_squash",         # root is squashed
        "c_ro": "allow r",
        "c_sub": "allow rwp path=/caps/sub",      # 'p' below one directory only
    }
    keyring = open("/ceph/build/keyring").read()
    with open("/ceph/build/keyring", "a") as f:
        for name, mds in clients.items():
            out = ceph("auth", "get-or-create", "client." + name,
                       "mon", "allow r", "mds", mds, "osd", osd)
            if "client.%s]" % name not in keyring:
                f.write(out)

    admin = mount("admin")
    for d in ("/caps", "/caps/sub"):
        try:
            admin.mkdir(d, 0o777)
        except cephfs.ObjectExists:
            pass
        admin.chmod(d, 0o777)
    for p in ("/caps/f", "/caps/imm", "/caps/sub/f", "/caps/x"):
        try:
            admin.setxattr(p, "ceph.immutable", b"0", 0)
        except cephfs.Error:
            pass
        fd = admin.open(p, "w", 0o666)
        admin.close(fd)
        admin.chmod(p, 0o666)
        admin.chown(p, 1000, 1000)
    admin.setxattr("/caps/x", "user.test", b"x", 0)
    admin.setxattr("/caps/imm", "ceph.immutable", b"1", 0)

    one = (b"1", 0)
    zero = (b"0", 0)

    # caps with 'p', uid 0: the reference
    check("admin (rwp), uid 0: set", err(admin.setxattr, "/caps/f", "ceph.immutable", *one), "ok")
    check("admin (rwp), uid 0: read back", admin.getxattr("/caps/f", "ceph.immutable"), b"1")
    check("admin (rwp), uid 0: clear with removexattr",
          err(admin.removexattr, "/caps/f", "ceph.immutable"), "ok")
    check("admin (rwp), uid 0: read back", admin.getxattr("/caps/f", "ceph.immutable"), b"0")

    # uid: the owner of the file is not enough
    check("admin (rwp), uid 1000 (the owner): set",
          as_uid(1000, "admin", "setxattr", "/caps/f", "ceph.immutable", *one), "EPERM")
    check("admin (rwp), uid 1000 (the owner): clear",
          as_uid(1000, "admin", "setxattr", "/caps/imm", "ceph.immutable", *zero), "EPERM")
    check("admin (rwp), uid 1000 (the owner): removexattr",
          as_uid(1000, "admin", "removexattr", "/caps/imm", "ceph.immutable"), "EPERM")

    # no 'p' in the MDS caps
    nop = mount("c_nop")
    check("rw without 'p', uid 0: set",
          err(nop.setxattr, "/caps/f", "ceph.immutable", *one), ("EACCES", "EPERM"))
    check("rw without 'p', uid 0: clear",
          err(nop.setxattr, "/caps/imm", "ceph.immutable", *zero), ("EACCES", "EPERM"))
    check("rw without 'p', uid 0: removexattr",
          err(nop.removexattr, "/caps/imm", "ceph.immutable"), ("EACCES", "EPERM"))
    check("rw without 'p': reads the flag", nop.getxattr("/caps/imm", "ceph.immutable"), b"1")
    check("rw without 'p': chmod of the immutable file", err(nop.chmod, "/caps/imm", 0o600), "EPERM")
    check("rw without 'p': unlink of the immutable file", err(nop.unlink, "/caps/imm"), "EPERM")
    nop.shutdown()

    # root_squash: root is no more than anyone else
    rsq = mount("c_rsq")
    check("rwp root_squash, uid 0: set",
          err(rsq.setxattr, "/caps/f", "ceph.immutable", *one), ("EACCES", "EPERM"))
    check("rwp root_squash, uid 0: clear",
          err(rsq.setxattr, "/caps/imm", "ceph.immutable", *zero), ("EACCES", "EPERM"))
    check("rwp root_squash, uid 0: removexattr",
          err(rsq.removexattr, "/caps/imm", "ceph.immutable"), ("EACCES", "EPERM"))
    rsq.shutdown()
    check("rwp root_squash, uid 1000: set",
          as_uid(1000, "c_rsq", "setxattr", "/caps/f", "ceph.immutable", *one), "EPERM")
    check("rwp root_squash, uid 1000: clear",
          as_uid(1000, "c_rsq", "setxattr", "/caps/imm", "ceph.immutable", *zero), "EPERM")

    # read-only caps
    ro = mount("c_ro")
    check("read-only: set", err(ro.setxattr, "/caps/f", "ceph.immutable", *one), ("EACCES", "EPERM"))
    check("read-only: clear", err(ro.setxattr, "/caps/imm", "ceph.immutable", *zero), ("EACCES", "EPERM"))
    check("read-only: reads the flag", ro.getxattr("/caps/imm", "ceph.immutable"), b"1")
    check("read-only: removexattr of an ordinary xattr",
          err(ro.removexattr, "/caps/x", "user.test"), ("EACCES", "EPERM"))
    check("read-only: ... which is still there", admin.getxattr("/caps/x", "user.test"), b"x")
    ro.shutdown()

    # 'p' on a path only: the client can only mount that path
    sub = mount("c_sub", b"/caps/sub")
    check("rwp path=/caps/sub: set below the path",
          err(sub.setxattr, "/f", "ceph.immutable", *one), "ok")
    check("rwp path=/caps/sub: seen by the admin", admin.getxattr("/caps/sub/f", "ceph.immutable"), b"1")
    check("rwp path=/caps/sub: clear below the path",
          err(sub.setxattr, "/f", "ceph.immutable", *zero), "ok")
    sub.shutdown()

    check("the flags are as the admin left them",
          [admin.getxattr("/caps/f", "ceph.immutable"),
           admin.getxattr("/caps/imm", "ceph.immutable")], [b"0", b"1"])

    # system inodes and other values
    check("the root directory can be immutable",
          err(admin.setxattr, "/", "ceph.immutable", *one), "ok")
    check("... and nothing is created in it then", err(admin.mkdir, "/newdir", 0o755), "EPERM")
    check("... until the flag is cleared", err(admin.setxattr, "/", "ceph.immutable", *zero), "ok")
    check("an empty value is refused",
          err(admin.setxattr, "/caps/f", "ceph.immutable", b"", 0), "EINVAL")
    check("\"true\" is accepted", err(admin.setxattr, "/caps/f", "ceph.immutable", b"true", 0), "ok")
    check("\"false\" is accepted", err(admin.setxattr, "/caps/f", "ceph.immutable", b"false", 0), "ok")
    check("XATTR_CREATE on the vxattr",
          err(admin.setxattr, "/caps/f", "ceph.immutable", b"1", 1), ("ok", "EEXIST", "EINVAL"))
    admin.setxattr("/caps/f", "ceph.immutable", b"0", 0)

    admin.setxattr("/caps/imm", "ceph.immutable", b"0", 0)
    admin.shutdown()
    print("##### %d failed%s" % (len(failed), ": " + "; ".join(failed) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
