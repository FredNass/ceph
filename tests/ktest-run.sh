#!/bin/bash
# ktest-run.sh <kernel-image-name> [test...]: boot the guest with that kernel, mount, run ktest.py
K=/root/cephfs-immutable/k
cd $K
./kvm-boot.sh $1 >/dev/null || exit 1
shift
./kmount.sh > $K/vm/kmount.log 2>&1 || { cat $K/vm/kmount.log; exit 1; }
scp -q -i $K/vm/id_vm -o IdentitiesOnly=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -P 2223 $K/ktest.py root@127.0.0.1:/root/ktest.py
./vssh "id -u 1000 >/dev/null 2>&1 || true; python3 /root/ktest.py $*; echo rc=\$?; dmesg | grep -c . "
