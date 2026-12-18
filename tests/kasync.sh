#!/bin/bash
# kasync.sh: in the guest, show whether unlinks in a fresh directory go out asynchronously
echo "func ceph_unlink +p" > /proc/dynamic_debug/control
D=/mnt/k1/au-$$; mkdir $D
# mknod is always a request to the MDS: its reply marks the dentry as the primary link
python3 -c 'import os,stat,sys
for i in range(1,6): os.mknod("%s/p%d" % (sys.argv[1], i), 0o644 | stat.S_IFREG)' $D
sleep 1; rm $D/p1; sleep 1
I=$(stat -c %i $D); for c in /sys/kernel/debug/ceph/*/caps; do grep -i $(printf "0x%x" $I) $c; done
dmesg -C; rm $D/p2; sleep 1; rm $D/p3; sleep 1
echo "async unlinks: $(dmesg | grep -c 'async unlink on')"
echo "func ceph_unlink -p" > /proc/dynamic_debug/control
rm -rf $D
