# Test scripts and rig

These are the scripts that ran, outside of what the Ceph series itself adds (`src/test/libcephfs/immutable.cc` and `qa/tasks/cephfs/test_immutable.py`). Two names that only exist on the lab host were generalized: the kernel build image (`localhost/kernel-build:latest`) and the path of the Debian cloud image. `oldfuse-run.sh` now takes the image of the older release as an argument. Paths under `/root/cephfs-immutable` are where the rig lived.

## Checks

| Script | Runs where | What it checks |
|---|---|---|
| `caps-test.py` | vstart container | who may set, clear and read the flag through libcephfs: MDS caps `rw`, `rwp`, `rwp root_squash`, `r`, path-restricted; uid 0 and the file owner. 34 checks |
| `denc.sh` | vstart container | `ceph-dencoder` round trips and decoding of ceph-object-corpus objects for the types that the series touches |
| `fuse-smoke.sh` | vstart container | `chattr`/`lsattr` and every kind of change through two ceph-fuse mounts; prints the commands and return codes |
| `doccheck.sh` | vstart container | Sphinx build of `doc/cephfs/immutable.rst` |
| `ktest.py` | KVM guest, new kernel | the kernel client on two mounts (two clients): ioctls, statx, xattr, every change refused and allowed again when the other client clears the flag, descriptors opened before the flag, write faults, callers with and without `CAP_LINUX_IMMUTABLE`, other inode types, snapshots, 20 s of concurrent flag changes. 134 checks |
| `kold.py` | KVM guest or old ceph-fuse container | what a client without the changes sees against the new MDS |
| `kasync.sh` | KVM guest | whether unlinks in a fresh directory go out asynchronously |

## Rig

| Script | Purpose |
|---|---|
| `cbuild.sh` | configure and build Ceph in a container, capped in memory and CPUs |
| `vstart-up.sh` | vstart cluster (1 mon, 3 OSD, 3 MDS) in a container on a private podman network, run by an unprivileged user as the qa tests expect |
| `qa-run.sh` | `vstart_runner.py` with teuthology in a venv; default test `tasks.cephfs.test_immutable` |
| `ksetup.sh`, `kbuild.sh` | kernel tree (ceph-client `testing`) and bzImage builds; extra `scripts/config` arguments give the debug kernel |
| `kvm-boot.sh`, `kvm-run.sh`, `vssh` | Debian 12 guest booted with a given bzImage, on the same podman network as the cluster |
| `kmount.sh` | mounts the file system twice in the guest (`/mnt/k1`, and `/mnt/k2` with `noshare`) |
| `ktest-run.sh`, `kall-run.sh` | boot, mount, run `ktest.py`/`kold.py`, collect the kernel log |
| `oldfuse-run.sh` | mounts with the ceph-fuse of an older release (Reef 18.2.8 was used) and runs `kold.py`. The monitors must allow the `aes` cipher for the old client's key |

## Test aid

`mds-async-dirops-test-aid.diff` is **not part of the series**. On the base used here the MDS never granted the caps for asynchronous directory operations to the kernel client, so the async unlink path of kernel patch 3 could not be reached. The diff bypasses the two conditions that prevented it, for that one test only.

## Logs

In `../logs/`:

| File | Run |
|---|---|
| `build-final3.log` | final build of the Ceph branch |
| `qa-final2.log` | `tasks.cephfs.test_immutable`, 7 tests |
| `kfinal-patched.log` | `ktest.py` on the patched kernel |
| `kfinal-debug.log` | `ktest.py` on the patched debug kernel |
| `kfinal-base-kold.log` | `kold.py` on the unpatched kernel |
| `oldfuse-reef.log` | `kold.py` with ceph-fuse 18.2.8 |
