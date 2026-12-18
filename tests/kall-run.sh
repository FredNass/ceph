#!/bin/bash
# kall-run.sh: the kernel client runs against the current vstart cluster, one after the other:
# an unpatched kernel (kold.py), then the patched and the patched debug kernels (ktest.py).
K=/root/cephfs-immutable/k
L=/root/cephfs-immutable/logs
cd $K
SCP="scp -q -i $K/vm/id_vm -o IdentitiesOnly=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -P 2223"
{
  ./kvm-boot.sh bzImage.base >/dev/null && ./kmount.sh > $K/vm/kmount.log 2>&1 || { cat $K/vm/kmount.log; echo BOOT_OR_MOUNT_FAILED; }
  $SCP $K/kold.py root@127.0.0.1:/root/kold.py
  ./vssh "uname -r; python3 /root/kold.py; echo rc=\$?; dmesg | grep -i -E 'ceph|BUG|WARNING|lockdep|KASAN' | tail -15"
} > $L/kfinal-base-kold.log 2>&1
./ktest-run.sh bzImage.patched > $L/kfinal-patched.log 2>&1
./vssh "uname -r; cat /proc/sys/kernel/tainted; dmesg | grep -i -E 'BUG|WARNING|lockdep|KASAN|circular|sleeping function' | tail -20" >> $L/kfinal-patched.log 2>&1
./ktest-run.sh bzImage.patched-debug > $L/kfinal-debug.log 2>&1
./vssh "uname -r; cat /proc/sys/kernel/tainted; dmesg | grep -i -E 'BUG|WARNING|lockdep|KASAN|circular|sleeping function' | tail -20" >> $L/kfinal-debug.log 2>&1
echo KALL_DONE >> $L/kfinal-debug.log
