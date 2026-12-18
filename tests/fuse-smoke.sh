#!/bin/bash
# fuse-smoke.sh: chattr/lsattr through a ceph-fuse mount (run inside cephimm-vstart)
cd /ceph/build
export CEPH_CONF=/ceph/build/ceph.conf
mkdir -p /mnt/a /mnt/b
mountpoint -q /mnt/a || bin/ceph-fuse -n client.admin /mnt/a >/dev/null 2>&1
mountpoint -q /mnt/b || bin/ceph-fuse -n client.admin /mnt/b >/dev/null 2>&1
t() { echo "\$ $*"; "$@" 2>&1 | sed 's/^/    /'; echo "    -> rc=${PIPESTATUS[0]}"; }
cd /mnt/a
rm -rf smoke; mkdir smoke; cd smoke
echo data > f
t lsattr f
t chattr +i f
t lsattr f
t getfattr --only-values -n ceph.immutable f; echo
t sh -c 'echo more >> f'
t rm -f f
t mv f g
t ln f l
t chmod 600 f
t setfattr -n user.x -v y f
t truncate -s 0 f
t cat f
t chattr +a f
t lsattr /mnt/b/smoke/f
t rm -f /mnt/b/smoke/f
t chattr -i /mnt/b/smoke/f
t lsattr f
t sh -c 'echo more >> f'
t cat f
mkdir d; touch d/x
t chattr +i d
t lsattr -d d
t touch d/y
t rm -f d/x
t sh -c 'echo ok >> d/x'
t chattr -i d
t rm -rf d
t lsattr -d /mnt/a
