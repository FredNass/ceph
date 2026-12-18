# CephFS immutable files (`chattr +i`): review hand-off

For Xiubo Li, from Fred. Written on 2026-12-18 by Claude Code, the AI coding assistant that wrote the code, at Fred's request.

**What is asked of you:** a design and code review of an implementation of [tracker #10679](https://tracker.ceph.com/issues/10679) before anything goes upstream. Nothing has been submitted: there is no pull request and nothing was sent to a mailing list. The commits carry no `Signed-off-by` yet; Fred adds his after review.

## Where everything is

| What | Where |
|---|---|
| Ceph series: 10 commits on `main` (`627a7f8238f`), 24 files, +1086/−10 | [FredNass/ceph `wip-cephfs-immutable`](https://github.com/FredNass/ceph/commits/wip-cephfs-immutable) ([diff against main](https://github.com/ceph/ceph/compare/main...FredNass:ceph:wip-cephfs-immutable)) |
| Kernel series: 5 commits on ceph-client `testing` (`52117d176e39`), 10 files, +145/−1 | [FredNass/ceph-client `wip-ceph-immutable`](https://github.com/FredNass/ceph-client/commits/wip-ceph-immutable) ([diff against testing](https://github.com/ceph/ceph-client/compare/testing...FredNass:ceph-client:wip-ceph-immutable)) |
| Kernel patches as files, with the draft cover letter | [`kernel/`](kernel/) |
| Test scripts and rig that are not part of the Ceph series | [`tests/`](tests/) |
| Logs of the final runs | [`logs/`](logs/) |
| Draft of the Ceph pull request description | [`PR-description.md`](PR-description.md) |

The Ceph branch is not rebased: `main` has moved since, and the commits are exactly the ones that were tested. The tree of the kernel branch is identical to the tree that was built and tested (`0b4e7bcc4ac4`).

## Background

The tracker dates from 2015 and is still in state New. The discussions that shaped the design:

- **Sage Weil, 2015** ([ceph-users](https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16584.html)): the MDS should check the flag and refuse to issue write caps; clients should return an error instead of waiting for those caps; relying on clients to cooperate is not the level of protection users of the flag expect.
- **Greg Farnum, 2015** ([1](https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16580.html), [2](https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16585.html)): storing the flag is easy, enforcement is the question; anything stronger than MDS enforcement needs OSD-side protection.
- **John Spray, 2015** ([1](https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16572.html), [2](https://www.mail-archive.com/ceph-users@lists.ceph.com/msg16583.html)): the clients have no `FS_IOC_GETFLAGS`/`SETFLAGS`; the VFS checks `S_IMMUTABLE` if the client publishes it; FUSE needs the check in userspace.
- **Ramana Raja and Jeff Layton, 2021** ([dev@ceph.io](https://lists.ceph.io/hyperkitty/list/dev@ceph.io/thread/TFJBGTNWRHVY7BP7QM7FIMGKYUILLSDK/)): do not overload the mode, use `inode_t`; the hard part is revving the protocol; add the ioctls to the kernel client and ceph-fuse; a libcephfs call was suggested; on local file systems a descriptor that is already open can still write.
- **Earlier attempt:** [ceph/ceph#26691](https://github.com/ceph/ceph/pull/26691) (WORM), closed unmerged in 2020.
- **Later requests on the tracker:** ransomware protection and retention (2021), a claim without a PR (2023), a bump in April 2026.

## The brief

Fred asked the assistant to:

1. start from the design those threads converged on;
2. implement it in Ceph (MDS, userspace client, ceph-fuse) and in the Linux kernel client;
3. test it thoroughly and look for the bugs and security problems it could introduce;
4. keep the code simple, readable and documented, and follow each project's contribution rules;
5. submit nothing: Fred reviews first, then a Ceph PR is opened with a short description that links the discussions. The kernel patches are reviewed, signed off and sent by a human.

Every design choice that the threads did not settle was made by the assistant and has **not** been ruled on by Fred. They are listed below so that you can.

## Design

Taken from the threads:

| Decision | Source |
|---|---|
| The MDS enforces: `EPERM` for every request that changes an immutable inode, and no write, buffer or exclusive caps on it | Sage, Greg |
| Clients know the flag and fail instead of waiting for caps | Sage |
| The flag lives in `inode_t`, not in the mode: `F_IMMUTABLE` (bit 2 of the existing `flags`), so no on-disk or journal format change | Jeff |
| The protocol carries it: a `u32 iflags` at the end of InodeStat (v10) and MClientCaps (v15), valid with the fields that the auth caps cover | Jeff |
| `chattr`/`lsattr` work in the kernel client and ceph-fuse | John, Ramana, Jeff |

Not settled by the threads, to be confirmed or overturned:

1. **Interface:** a vxattr, `ceph.immutable` (`1`/`0`, `rmxattr` clears, `getfattr` reads). Every existing client can use it. No new public libcephfs symbol, where Jeff suggested one.
2. **Who may change it:** caller uid 0, with write access and the `p` flag in the MDS caps; `root_squash` applies. The MDS has no notion of `CAP_LINUX_IMMUTABLE`.
3. **Error code:** `EPERM`, as the VFS returns, where Sage floated `EROFS`.
4. **Open descriptors:** a write through a descriptor opened before the flag was set fails. This follows from revoking the write caps and is stricter than local file systems.
5. **No feature bit:** only encoding versions change. An MDS without the series answers `EINVAL` for the unknown vxattr.
6. **Kernel client does not set `S_IMMUTABLE`.** The flag is only current while `As` is issued, and the VFS tests `S_IMMUTABLE` before calling the file system: a stale bit would keep refusing changes after another client cleared the flag.
7. **Scope:** regular files and directories only; system inodes other than the root are refused; snapshots of an immutable directory can still be created and removed; not inherited; no append-only flag; no OSD-side enforcement, so this is not WORM.

## Ceph series

| # | Commit | What it does |
|---|---|---|
| 1 | `mds: add the immutable inode flag and the ceph.immutable vxattr` | `inode_t::F_IMMUTABLE`, set/get in `handle_client_setvxattr`/`getvxattr` |
| 2 | `mds: require write access to remove an xattr` | `handle_client_removexattr` only checked access for policy vxattrs; it now requires `MAY_WRITE`. A behaviour change by itself, with a release note; could be its own PR |
| 3 | `mds: refuse to change immutable inodes` | `check_access()` split into `check_session_access()` + `check_immutable()`; explicit checks and `policylock` rdlocks |
| 4 | `mds: do not issue write caps on immutable inodes` | `CInode::get_caps_immutable_mask()` |
| 5 | `mds: ignore what a client flushes for an immutable inode` | `Locker::_do_cap_update()` acknowledges and drops dirty fields |
| 6 | `mds,messages: send the inode flags to the clients` | `iflags` in InodeStat v10 and MClientCaps v15; `As` issued to clients that want masked caps |
| 7 | `client: fail writes to an immutable file with EPERM` | `Client::get_caps()`; internal `ll_get_iflags()`/`ll_set_iflags()` |
| 8 | `ceph-fuse: support the immutable flag in FS_IOC_GETFLAGS/SETFLAGS` | also `FS_IOC_FSGETXATTR`/`FSSETXATTR`, which the kernel uses to read the old flags |
| 9 | `qa,test: add tests for the immutable flag` | `src/test/libcephfs/immutable.cc`, `qa/tasks/cephfs/test_immutable.py`, `fs:functional` yaml |
| 10 | `doc/cephfs: document immutable files and directories` | `doc/cephfs/immutable.rst`, release note |

### MDS rules

- **Where the flag lives.** `inode_t::flags`, next to `F_QUIESCE_BLOCK`. It is protected by the `policylock` and replicated with it.
- **Changing it.** The request xlocks `policylock` (through `xlock_policylock()`) and also `authlock`, `filelock`, `linklock` and `xattrlock`. Taking them lets changes in progress finish, has every client flush and release the caps that allow it to change the inode, and drops the cached flag (`As`). `no_early_reply` is set, because caps are issued from the journaled inode. Setting a value that is already set returns 0 without journaling.
- **Refusing changes.** `check_access()` calls `check_immutable()` for `MAY_WRITE` without `MAY_SNAPSHOT`. That covers open for write, `O_TRUNC`, create/mknod/mkdir/symlink in the directory, setattr, setxattr/removexattr, layouts, link (target and directory), and the directories and source inode of unlink and rename. Explicit calls cover the unlink/rmdir victim, the inode that a rename overwrites, every other `ceph.*` vxattr, and the parent directory for `ceph.alternate_name`.
- **Projected inode, client requests only.** `check_immutable()` reads the projected inode and applies only when `mdr->session` is set, so stray reintegration and other internal requests are not affected.
- **Replicas.** Where the checked inode may be a replica, the request holds an rdlock on its `policylock`: the parent directory in `path_traverse()` and `rdlock_two_paths_xlock_destdn()` (only when this rank is not auth), the link target, the unlink victim, and the source and overwritten inodes of a rename.
- **Caps.** `get_caps_immutable_mask()` is `CEPH_CAP_PIN | CEPH_CAP_ANY_RD` for an immutable inode. It is applied wherever the quiesce mask is: `get_caps_allowed_by_type()`, `get_caps_careful()`, `get_xlocker_mask()` and `get_caps_wanted()`, the last so that a client that wants `Fw` does not take the read caps away from the others. `max_size` is not grown.
- **Telling the clients.** In `issue_caps()`, a client that wants a masked cap is also issued `As`, which carries the flag. This is how a writer that is waiting learns that it should stop.

## Kernel series

| # | Patch | What it does |
|---|---|---|
| 1 | `ceph: keep the inode flags that the MDS sends` | decodes `iflags` into `ci->i_iflags` |
| 2 | `ceph: fail writes to an immutable file with -EPERM` | in the path that waits for `Fw`; write faults get `SIGBUS` |
| 3 | `ceph: ask the MDS before opening or unlinking an immutable inode` | no local open for write and no async unlink when the inode is, or may be, immutable |
| 4 | `ceph: support the immutable flag in FS_IOC_GETFLAGS and FS_IOC_SETFLAGS` | `->fileattr_get`/`->fileattr_set`, `STATX_ATTR_IMMUTABLE` |
| 5 | `ceph: require CAP_LINUX_IMMUTABLE to set the ceph.immutable xattr` | separable; only matters for root without the capability |

`ci->i_iflags` is trusted only while `As` is issued. `checkpatch.pl --strict` reports only the missing sign-off and one "prefer BIT()" check, left as is to match the neighbouring definitions. The draft cover letter in [`kernel/`](kernel/) discloses the use of an AI assistant, as `Documentation/process/generated-content.rst` asks.

## Testing

All runs used a vstart cluster (1 mon, 3 OSD, 3 MDS) built from the branch, on x86_64.

| Test | Result |
|---|---|
| `ceph_test_libcephfs --gtest_filter='LibCephFS.Immutable*'` | 4/4 |
| `tasks.cephfs.test_immutable` with vstart_runner and ceph-fuse (files, directories, chattr, open files, MDS caps, failover, two active MDS) | 7/7 |
| Permission matrix through libcephfs, [`tests/caps-test.py`](tests/caps-test.py): `rw`, `rwp`, `rwp root_squash`, `r`, path-restricted caps; uid 0 and file owner | 34/34 |
| Encoding, [`tests/denc.sh`](tests/denc.sh): round trips of `inode_t` and `InodeStore`; corpus objects of older versions for `MClientCaps`, `MClientReply`, `inode_t`, `InodeStore` | 0 failures |
| Patched kernel, two mounts as two clients, [`tests/ktest.py`](tests/ktest.py) | 134 pass, 0 fail |
| Same on a debug kernel (lockdep, KASAN, `DEBUG_ATOMIC_SLEEP`, `DEBUG_LIST`) | 134 pass, 0 fail, clean kernel log, not tainted |
| Unpatched kernel against the new MDS, [`tests/kold.py`](tests/kold.py) | every change refused with `EPERM` |
| ceph-fuse 18.2.8 (Reef) against the new MDS | mounts, decodes, every change refused with `EPERM` |
| Sphinx build of the new doc page | no warning |

Caveats on these results:

- The qa run failed once before the final run: the new `test_mds_caps` left a second client with reduced caps and broke `test_multimds`. The test now restores them.
- The async unlink path of kernel patch 3 was only exercised with an MDS changed for that purpose ([`tests/mds-async-dirops-test-aid.diff`](tests/mds-async-dirops-test-aid.diff)), on the previous revision of the patches, which differs by one comment. With the unmodified MDS the kernel never unlinked asynchronously (see side findings).
- The binaries of the final runs were built one commit before the tip. The tip differs by documentation only; the libcephfs and permission tests were run again on it.

**Not tested:** teuthology; xfstests and the kclient suites; `make check`; each commit building on its own; a new client against an MDS without the series (read from the code only); fscrypt directories; async creates in an immutable directory; NFS-Ganesha and Samba; architectures other than x86_64; Windows and FreeBSD builds.

## Known limits

- **Older clients with a file open for write** when the flag is set wait in `write()` until the flag is cleared. A signal interrupts the wait with the kernel client. It does not with ceph-fuse: the writer cannot be killed until the flag is cleared.
- **Older kernel with `nowsync`** may report success for the unlink of an immutable file while the MDS refuses it.
- **`CAP_LINUX_IMMUTABLE` is a client-side check.** On kernels without patch 5, uid 0 inside a container can clear the flag with `setfattr` if the client has `p`. With ceph-fuse and libcephfs the only rule is uid 0. The doc says not to give `p` to clients whose root must not change the flag.
- **Subvolume removal and anything else that deletes trees** (mgr/volumes purge, cephfs-mirror on the target side) fails on immutable entries until the flag is cleared. Neither was adapted or tested.
- **OSD access.** A client with OSD caps on the data pool can still overwrite the objects.

## Where a second pair of eyes matters most

1. **The lock set that changes the flag.** Five xlocks in one request (`policy`, `auth`, `file`, `link`, `xattr`). Is the ordering safe against the other multi-lock requests, and with the inode exported in between?
2. **Projected inode for the checks, committed inode for the caps.** The reasoning is that the xlocks keep write caps away until the change is journaled, and that clearing the flag does not reply early. Is there a window?
3. **Dropping dirty cap flushes** (commit 5). The argument is that the flag is only set after every client flushed, so anything that arrives later was already journaled before the flag, including a flush resent after a failover. Does that hold for snap flushes (`_do_snap_update()` is not touched) and for cap import/export?
4. **The unlink check** is skipped once peers have witnessed the request (`mdr->more()->witnessed`). Is that the right condition for a retried request?
5. **Extra `policylock` rdlocks on replicas** in `path_traverse()` and the rename path: acceptable cost and no new deadlock?
6. **Mixed versions.** The bit should survive in an MDS without the series (the flags byte is stored whole), which does not enforce it. This was not tested. Nothing gates the feature on the MDS side (no compat or feature flag). Is that acceptable during upgrades, or should setting the flag require something in the MDSMap?
7. **Quiesce and quarantine.** The immutable mask sits next to both. Any interaction worth a test?
8. **A free bit of `inode_t::flags`** (3 of 8 now used) against a new field with an encoding bump.

## Side findings, outside the series

- On this `main`, the MDS never granted the caps for async directory operations to the kernel client in these tests: `Locker::create_lock_cache()` returns when the client lacks the cap it is about to be given (check added by `9b4a93f2b7b`), and null dentry leases do not carry `CEPH_LEASE_PRIMARY_LINK`. Worth checking; the test aid above bypasses both.
- `CEPHFS_FEATURE_SUBVOLUME_METRICS` is bit 22 in the kernel and `CEPHFS_FEATURE_CHARMAP` is bit 22 in userspace. Possible collision, not verified.
- `CephFSTestCase.setUp()` resets the auth caps of the first client only (a `break` where a `continue` seems intended).
- `rmdir` of a non-empty immutable directory returns `ENOTEMPTY`, not `EPERM`: the unlocked emptiness check runs first.
- The kernel `fileattr_get` added here does not report `FS_ENCRYPT_FL` for fscrypt inodes.
- `Inode::i_flags` and `is_encrypted()` in the userspace client look unused.

One further finding, which predates the series, is left out of this page. Fred will send it to you directly.

## Reproducing

```
# Ceph
git fetch https://github.com/FredNass/ceph.git wip-cephfs-immutable
bin/ceph_test_libcephfs --gtest_filter='LibCephFS.Immutable*'
python3 ../qa/tasks/vstart_runner.py tasks.cephfs.test_immutable

# kernel
git fetch https://github.com/FredNass/ceph-client.git wip-ceph-immutable
```

[`tests/README.md`](tests/README.md) describes the scripts and the rig (containers for the build and the vstart cluster, a KVM guest for the kernels).
