#!/bin/sh
# kvm-run.sh <kernel-image-name>: runs inside the cephimm-kvm container (see kvm-boot.sh)
cd /k/vm
[ -f disk.qcow2 ] || qemu-img create -q -f qcow2 -F qcow2 -b base.qcow2 disk.qcow2 8G
[ -f seed.iso ] || genisoimage -quiet -output seed.iso -volid cidata -joliet -rock seed/user-data seed/meta-data
exec qemu-system-x86_64 -enable-kvm -cpu host -smp 4 -m 3072 -kernel /k/out/$1 \
  -append "root=/dev/vda1 rw console=ttyS0 panic_on_warn=0" \
  -drive file=disk.qcow2,if=virtio,format=qcow2 -drive file=seed.iso,if=virtio,format=raw,readonly=on \
  -netdev user,id=n0,hostfwd=tcp:0.0.0.0:2223-:22 -device virtio-net-pci,netdev=n0 \
  -display none -serial file:/k/vm/serial-$1.log -monitor none
