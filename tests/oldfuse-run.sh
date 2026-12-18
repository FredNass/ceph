#!/bin/bash
# oldfuse-run.sh [image]: mount the vstart file system twice with the ceph-fuse of an
# older release (container "cephimm-old" on the network "cephimm") and run kold.py.
IMG=${1:?usage: oldfuse-run.sh <container image of an older Ceph release>}
W=/root/cephfs-immutable
# needs "aes" in the allowed ciphers of the monitors, and as the service cipher
podman exec cephimm-vstart bash -c "cd /ceph/build && C='./bin/ceph -c ceph.conf'
  FS=\$(\$C fs ls -f json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)[0][\"name\"])')
  \$C auth get-or-create client.old --key_type aes >/dev/null 2>&1
  \$C auth caps client.old mon 'allow r' mds 'allow rwp' osd \"allow rw tag cephfs data=\$FS\" >/dev/null 2>&1
  \$C auth get client.old 2>/dev/null" > $W/old.keyring || exit 1
grep -q "key = " $W/old.keyring || { echo "no key for client.old"; exit 1; }
MON=$(podman exec cephimm-vstart bash -c "grep -m1 'mon host' /ceph/build/ceph.conf | sed 's/.*= *//'")
printf '[global]\nmon host = %s\n' "$MON" > $W/old.conf
podman rm -f cephimm-old >/dev/null 2>&1
podman run -d --name cephimm-old --network cephimm --memory 3g --memory-swap 3g \
  --device /dev/fuse --cap-add SYS_ADMIN --security-opt label=disable \
  -v $W/old.keyring:/etc/ceph/ceph.client.old.keyring:ro -v $W/old.conf:/etc/ceph/ceph.conf:ro \
  -v $W/k/kold.py:/kold.py:ro --entrypoint sleep $IMG infinity >/dev/null || exit 1
podman exec cephimm-old bash -c '
  ceph-fuse --version
  mkdir -p /mnt/k1 /mnt/k2
  for m in k1 k2; do
    timeout 60 ceph-fuse -n client.old /mnt/$m 2>&1 | tail -2
    mountpoint -q /mnt/$m || { echo "mount of /mnt/$m failed"; exit 1; }
  done
  python3 /kold.py'
rc=$?
podman rm -f cephimm-old >/dev/null 2>&1
exit $rc
