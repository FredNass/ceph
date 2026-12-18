**Title:** mds,client: add immutable files and directories (chattr +i)

Adds an immutable flag to CephFS inodes. An immutable file or directory cannot be written, truncated, removed, renamed or linked to, and its attributes cannot change, for any user, until the flag is cleared.

Fixes: https://tracker.ceph.com/issues/10679

## Design

This implements what came out of the 2015 ceph-users thread and of its 2021 follow-up on dev@:

- **The MDS enforces the flag** and does not rely on the clients: it replies `EPERM` to the requests that change an immutable inode, issues no write or exclusive caps on it, and ignores cap flushes for it (Sage Weil [1], Greg Farnum [2]).
- **Clients fail instead of waiting** for caps that they will not get (Sage [1]). With `EPERM`, as local file systems do, where `EROFS` was floated.
- **The flag is stored in `inode_t`**, in a free bit of the existing `flags`, and not in the mode (Jeff Layton [3], after John Spray's first idea [4]). The on-disk format does not change.
- **The protocol is revved** to carry it (Jeff [3]): a new `iflags` field in InodeStat (v10) and MClientCaps (v15), covered by the auth caps. Older clients skip it.
- **`chattr` and `lsattr`** work with ceph-fuse (`FS_IOC_GETFLAGS`/`FS_IOC_SETFLAGS`; John [4] [5], Ramana Raja [3]). The kernel client patches go to ceph-devel separately.

Choices that those threads left open:

- The flag is set, cleared and read with a vxattr, `ceph.immutable`, that the MDS handles: every existing client can manage it with setxattr. For this reason there is no new libcephfs call (Jeff suggested one [3]; it is easy to add on top).
- Changing it takes uid 0 and `rw` + `p` in the MDS caps; `root_squash` applies. The MDS cannot check `CAP_LINUX_IMMUTABLE`.
- A write through a file descriptor opened before the flag was set fails too. This comes with revoking the write caps, and is stricter than local file systems ([3]).
- No feature bit: nothing depends on what the client knows. An older MDS refuses the vxattr with `EINVAL`.
- Snapshots of an immutable directory can be created and removed.
- Regular files and directories only. Not inherited, no append-only flag.
- This is not WORM: the OSDs do not know about the flag (Greg [2]), and whoever may set it may clear it.

## Notes for reviewers

- `mds: require write access to remove an xattr` closes a gap that the feature depends on: removexattr did not check `MAY_WRITE`. It changes behaviour on its own, and can go in a separate PR.
- An older client that has a file open for write when the flag is set waits, on its next write, until the flag is cleared. This is documented.

## Testing

- `ceph_test_libcephfs --gtest_filter='LibCephFS.Immutable*'` (new).
- `qa/tasks/cephfs/test_immutable.py` (new, in `fs:functional`), run with vstart_runner and ceph-fuse: files, directories, chattr, open files, MDS caps, MDS failover, two active MDS.
- Kernel client (ceph-client `testing`, with and without the kernel patches) and ceph-fuse of Reef against this MDS.
- Not run: teuthology.

[1] https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16584.html
[2] https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16585.html
[3] https://lists.ceph.io/hyperkitty/list/dev@ceph.io/thread/TFJBGTNWRHVY7BP7QM7FIMGKYUILLSDK/
[4] https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16572.html
[5] https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16583.html

## Checklist
- Tracker (select at least one)
  - [x] References tracker ticket
  - [ ] Very recent bug; references commit where it was introduced
  - [x] New feature (ticket optional)
  - [ ] Doc update (no ticket needed)
  - [ ] Code cleanup (no ticket needed)
- Component impact
  - [ ] Affects [Dashboard](https://tracker.ceph.com/projects/dashboard/issues/new), opened tracker ticket
  - [ ] Affects [Orchestrator](https://tracker.ceph.com/projects/orchestrator/issues/new), opened tracker ticket
  - [x] No impact that needs to be tracked
- Documentation (select at least one)
  - [x] Updates relevant documentation
  - [ ] No doc update is appropriate
- Tests (select at least one)
  - [x] Includes [unit test(s)](https://docs.ceph.com/en/latest/dev/developer_guide/tests-unit-tests/)
  - [x] Includes [integration test(s)](https://docs.ceph.com/en/latest/dev/developer_guide/testing_integration_tests/)
  - [ ] Includes bug reproducer
  - [ ] No tests

🤖 Generated with [Claude Code](https://claude.com/claude-code)
