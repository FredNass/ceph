#!/bin/bash
# ksetup.sh: own kernel tree for the CephFS immutable work, kept apart from other work on the host
set -e
mkdir -p /root/cephfs-immutable/k
cd /root/cephfs-immutable/k
if [ ! -d linux/.git ]; then
  podman run --rm --security-opt label=disable -v /root/cephfs-immutable/k:/k localhost/kernel-build:latest bash -c '
    set -e
    git config --global --add safe.directory "*"
    git clone -q --depth=1 https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git /k/linux
    cd /k/linux
    git fetch -q --depth=1 https://github.com/ceph/ceph-client.git testing:refs/remotes/ceph-client/testing || echo FETCH_TESTING_FAILED
    git log --format="%h %ad %s" --date=short -1 origin/master
    git log --format="%h %ad %s" --date=short -1 ceph-client/testing || true
    make -s kernelversion
  '
fi
echo KSETUP_DONE
