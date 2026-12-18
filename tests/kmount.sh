#!/bin/bash
# kmount.sh: mount the vstart CephFS twice in the guest (/mnt/k1, and /mnt/k2 as another client)
K=/root/cephfs-immutable/k
KEY=$(podman exec cephimm-vstart /ceph/build/bin/ceph -c /ceph/build/ceph.conf auth get-key client.admin 2>/dev/null)
MON=$(podman exec cephimm-vstart sed -n 's/.*mon host = *\[v2:\([0-9.:]*\),.*/\1/p' /ceph/build/ceph.conf)
$K/vssh "umount /mnt/k1 /mnt/k2 2>/dev/null; mkdir -p /mnt/k1 /mnt/k2
  mount -t ceph $MON:/ /mnt/k1 -o name=admin,secret=$KEY,ms_mode=prefer-crc &&
  mount -t ceph $MON:/ /mnt/k2 -o name=admin,secret=$KEY,ms_mode=prefer-crc,noshare &&
  grep ceph /proc/mounts | sed 's/secret=[^,]*/secret=<hidden>/'; dmesg | tail -5"
