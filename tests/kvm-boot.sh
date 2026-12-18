#!/bin/bash
# kvm-boot.sh <kernel-image-name>: (re)start the test guest with that kernel and wait for ssh.
# The guest runs in the container "cephimm-kvm", on the podman network "cephimm", so that it
# reaches the vstart cluster of cephimm-vstart. Everything lives in /root/cephfs-immutable/k/vm.
K=/root/cephfs-immutable/k
mkdir -p $K/vm/seed; cd $K/vm
[ -f base.qcow2 ] || cp /root/images/debian-12-generic-amd64.qcow2 base.qcow2
[ -f id_vm ] || ssh-keygen -q -t ed25519 -N '' -C cephimm-vm -f id_vm
if [ ! -f seed/user-data ]; then
  printf '#cloud-config\ndisable_root: false\nssh_pwauth: false\nusers:\n  - name: root\n    ssh_authorized_keys:\n      - %s\n' "$(cat id_vm.pub)" > seed/user-data
  printf 'instance-id: cephimm-vm-1\nlocal-hostname: cephimm\n' > seed/meta-data
fi
if podman ps --format '{{.Names}}' | grep -qx cephimm-kvm; then
  $K/vssh 'sync; poweroff' >/dev/null 2>&1
  for i in $(seq 20); do podman ps --format '{{.Names}}' | grep -qx cephimm-kvm || break; sleep 1; done
fi
podman rm -f cephimm-kvm >/dev/null 2>&1
podman run -d --name cephimm-kvm --network cephimm --memory 4g --device /dev/kvm -p 127.0.0.1:2223:2223 \
  --security-opt label=disable -v $K:/k localhost/kernel-build:latest /k/kvm-run.sh $1 >/dev/null
for i in $(seq 60); do $K/vssh 'uname -r' 2>/dev/null && exit 0; sleep 3; done
echo "guest did not come up"; tail -c 1500 serial-$1.log; exit 1
