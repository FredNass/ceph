"""
The immutable flag of files and directories (chattr +i).
"""

import logging

from teuthology.exceptions import CommandFailedError

from tasks.cephfs.cephfs_test_case import CephFSTestCase

log = logging.getLogger(__name__)


class TestImmutable(CephFSTestCase):
    CLIENTS_REQUIRED = 2
    MDSS_REQUIRED = 2

    def _set_immutable(self, mount, path, value=True):
        mount.setfattr(path, "ceph.immutable", "1" if value else "0",
                       sudo=True)

    def _is_immutable(self, mount, path):
        return mount.getfattr(path, "ceph.immutable") == "1"

    def _assert_eperm(self, mount, cmd):
        """
        Run a shell command as root, who is refused as everyone else is.
        """
        mount.negtestcmd_as_root(args=cmd, retval=1,
                                 errmsgs="operation not permitted",
                                 cwd=mount.mountpoint)

    def _chattr_supported(self, mount):
        """
        Whether the client implements the ioctls of chattr(1) and lsattr(1).
        A client that does knows about the flag.
        """
        p = mount.run_shell(["lsattr", "-d", "."], check_status=False)
        return p.returncode == 0

    def test_file(self):
        """
        That an immutable file can be read, and nothing else.
        """
        self.mount_a.write_file("file", "data")
        self.mount_a.write_file("other", "data")
        self.mount_a.run_shell(["ln", "file", "link"])
        self.mount_a.setfattr("file", "user.test", "x")

        self._set_immutable(self.mount_a, "file")
        self.assertTrue(self._is_immutable(self.mount_a, "file"))
        self.assertTrue(self._is_immutable(self.mount_b, "link"))

        for mount in (self.mount_a, self.mount_b):
            for cmd in ("echo more >> file",
                        "truncate -s 0 file",
                        "chmod 600 file",
                        "chown 1 file",
                        "touch file",
                        "setfattr -n user.test -v y file",
                        "setfattr -x user.test file",
                        "rm -f file",
                        "rm -f link",
                        "ln file link2",
                        "mv file moved",
                        "mv other file"):
                self._assert_eperm(mount, cmd)
            self.assertEqual(mount.read_file("file"), "data")
            self.assertEqual(mount.getfattr("file", "user.test"), "x")

        # only root changes the flag
        with self.assertRaises(CommandFailedError):
            self.mount_a.setfattr("file", "ceph.immutable", "0")
        self.assertTrue(self._is_immutable(self.mount_a, "file"))

        self._set_immutable(self.mount_b, "file", False)
        self.assertFalse(self._is_immutable(self.mount_a, "file"))
        self.mount_a.run_shell_payload("echo more >> file && mv other file")
        self.mount_b.run_shell(["rm", "file", "link"])

    def test_dir(self):
        """
        That no entry is added to or removed from an immutable directory, and
        that what the directory holds is not immutable.
        """
        self.mount_a.run_shell(["mkdir", "-p", "dir/subdir", "empty"])
        self.mount_a.write_file("dir/file", "data")
        self.mount_a.write_file("outside", "data")

        self._set_immutable(self.mount_a, "dir")
        self._set_immutable(self.mount_a, "empty")

        for mount in (self.mount_a, self.mount_b):
            for cmd in ("echo data > dir/new",
                        "mkdir dir/new",
                        "ln -s target dir/new",
                        "ln outside dir/new",
                        "mv outside dir/new",
                        "rm -f dir/file",
                        "rmdir dir/subdir",
                        "mv dir/file dir/new",
                        "mv dir/file new",
                        "rmdir empty",
                        "mv dir new",
                        "chmod 700 dir",
                        "setfattr -n ceph.quota.max_files -v 10 dir"):
                self._assert_eperm(mount, cmd)
            self.assertEqual(sorted(mount.ls("dir")), ["file", "subdir"])

        self.assertFalse(self._is_immutable(self.mount_b, "dir/file"))
        self.mount_b.run_shell_payload(
            "echo more >> dir/file && touch dir/subdir/new")

        self._set_immutable(self.mount_a, "dir", False)
        self._set_immutable(self.mount_a, "empty", False)
        self.mount_b.run_shell_payload("mv outside dir/new && rmdir empty")

    def test_chattr(self):
        """
        That chattr(1) and lsattr(1) set and show the flag.
        """
        if not self._chattr_supported(self.mount_a):
            self.skipTest("the client does not implement FS_IOC_GETFLAGS")

        def lsattr(mount):
            return mount.get_shell_stdout(["lsattr", "file"]).split()[0]

        self.mount_a.write_file("file", "data")
        self.assertNotIn("i", lsattr(self.mount_a))

        # the owner of the file needs CAP_LINUX_IMMUTABLE as well
        with self.assertRaises(CommandFailedError):
            self.mount_a.run_shell(["chattr", "+i", "file"])
        self.mount_a.run_shell(["sudo", "chattr", "+i", "file"])
        self.assertIn("i", lsattr(self.mount_a))
        self.assertIn("i", lsattr(self.mount_b))
        self.assertTrue(self._is_immutable(self.mount_b, "file"))
        self._assert_eperm(self.mount_b, "rm -f file")

        # the append-only flag is not implemented
        with self.assertRaises(CommandFailedError):
            self.mount_a.run_shell(["sudo", "chattr", "+a", "file"])

        with self.assertRaises(CommandFailedError):
            self.mount_a.run_shell(["chattr", "-i", "file"])
        self.mount_b.run_shell(["sudo", "chattr", "-i", "file"])
        self.assertNotIn("i", lsattr(self.mount_a))
        self.assertFalse(self._is_immutable(self.mount_a, "file"))
        self.mount_a.run_shell(["rm", "file"])

    def test_open_file(self):
        """
        That a client which has the file open for writing when another one
        sets the flag cannot write to it any longer.
        """
        if not self._chattr_supported(self.mount_b):
            # it waits for the caps to write until the flag is cleared
            self.skipTest("the client does not know about the flag")

        writer = self.mount_b.run_shell(
            ["bash", "-c",
             "exec 3>>file && echo before >&3 && "
             "while [ ! -e go ]; do sleep 1; done && echo after >&3"],
            wait=False)

        def written():
            return ("file" in self.mount_a.ls() and
                    self.mount_a.read_file("file") == "before")
        self.wait_until_true(written, timeout=30)

        self._set_immutable(self.mount_a, "file")
        self.mount_a.run_shell(["touch", "go"])
        with self.assertRaises(CommandFailedError):
            writer.wait()
        self.assertIn("Operation not permitted", writer.stderr.getvalue())

        # what was written before the flag is there
        self.assertEqual(self.mount_a.read_file("file"), "before")
        self._set_immutable(self.mount_a, "file", False)

    def test_mds_caps(self):
        """
        That a client changes the flag with the 'p' flag in its MDS caps
        only, and that root_squash keeps root from doing it.
        """
        self.mount_a.write_file("file", "data")
        self._set_immutable(self.mount_a, "file")

        def set_mds_caps(mds_caps):
            self.run_ceph_cmd(
                "auth", "caps", "client.{0}".format(self.mount_b.client_id),
                "mon", "allow r", "mds", mds_caps,
                "osd", "allow rw tag cephfs data={0}".format(self.fs.name))

        # give the client its caps back for the tests that follow
        self.addCleanup(set_mds_caps, "allow")

        for mds_caps in ("allow rw", "allow rwp root_squash"):
            set_mds_caps(mds_caps)
            self.mount_b.umount_wait()
            self.mount_b.mount_wait()

            self.assertTrue(self._is_immutable(self.mount_b, "file"))
            with self.assertRaises(CommandFailedError):
                self._set_immutable(self.mount_b, "file", False)
            with self.assertRaises(CommandFailedError):
                self.mount_b.run_shell(
                    ["sudo", "setfattr", "-x", "ceph.immutable", "file"])
            self.assertTrue(self._is_immutable(self.mount_a, "file"))

        self._set_immutable(self.mount_a, "file", False)

    def test_failover(self):
        """
        That the flag is there when another MDS takes over.
        """
        self.mount_a.run_shell(["mkdir", "dir"])
        self.mount_a.write_file("dir/file", "data")
        self._set_immutable(self.mount_a, "dir/file")
        self._set_immutable(self.mount_a, "dir")

        self.fs.rank_fail()
        self.fs.wait_for_daemons()

        for path in ("dir", "dir/file"):
            self.assertTrue(self._is_immutable(self.mount_a, path))
        for mount in (self.mount_a, self.mount_b):
            self._assert_eperm(mount, "echo more >> dir/file")
            self._assert_eperm(mount, "rm -f dir/file")
            self._assert_eperm(mount, "echo data > dir/new")

        self._set_immutable(self.mount_a, "dir", False)
        self._set_immutable(self.mount_a, "dir/file", False)
        self.mount_b.run_shell(["rm", "-r", "dir"])

    def test_multimds(self):
        """
        That a rank which is not auth for an immutable inode refuses to change
        it too.
        """
        self.fs.set_max_mds(2)
        status = self.fs.wait_for_daemons()

        # the entries of "dir" are on rank 1, and its inode on rank 0
        self.mount_a.run_shell(["mkdir", "dir", "rank0"])
        self.mount_a.write_file("dir/file", "data")
        self.mount_a.write_file("rank0/file", "data")
        self.mount_a.setfattr("dir", "ceph.dir.pin", "1")
        self._wait_subtrees([("/dir", 1)], status=status, rank=1)

        self._set_immutable(self.mount_a, "dir")
        for cmd in ("echo data > dir/new",
                    "rm -f dir/file",
                    "mv dir/file dir/new",
                    "mv dir/file rank0/new",
                    "mv rank0/file dir/new",
                    "ln rank0/file dir/new"):
            self._assert_eperm(self.mount_b, cmd)
        self._set_immutable(self.mount_a, "dir", False)
        self.mount_b.run_shell_payload("touch dir/new && rm dir/new")

        # a file of rank 1, and names for it on rank 0
        self._set_immutable(self.mount_a, "dir/file")
        for cmd in ("ln dir/file rank0/new",
                    "mv dir/file rank0/new",
                    "mv rank0/file dir/file"):
            self._assert_eperm(self.mount_b, cmd)
        self._set_immutable(self.mount_a, "dir/file", False)
        self.mount_b.run_shell_payload(
            "ln dir/file rank0/new && mv rank0/file dir/file")
