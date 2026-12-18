#!/bin/bash
# kbuild.sh <outname> [scripts/config args...]: build a bzImage from /root/cephfs-immutable/k/linux
# into /root/cephfs-immutable/k/out/<outname>, in a memory- and CPU-capped container.
out=$1; shift
mkdir -p /root/cephfs-immutable/k/out
exec podman run --rm --replace --name cephimm-kbuild --memory 10g --memory-swap 10g --cpuset-cpus 36-55 \
  --security-opt label=disable -v /root/cephfs-immutable/k:/k -w /k/linux -e OUT="$out" -e CFG="$*" \
  localhost/kernel-build:latest bash -c '
    set -e -o pipefail; rm -f /k/out/$OUT
    git config --global --add safe.directory "*"
    make -s x86_64_defconfig kvm_guest.config >/dev/null
    ./scripts/config -e CEPH_LIB -e CEPH_FS -e CEPH_FS_POSIX_ACL -e DYNAMIC_DEBUG -e FUSE_FS \
      -e AUTOFS_FS -e FHANDLE -e CGROUPS $CFG
    make -s olddefconfig
    make -s -j20 bzImage > /k/out/$OUT.log 2>&1 || { tail -40 /k/out/$OUT.log; exit 1; }
    grep -c -i "warning" /k/out/$OUT.log || true
    cp arch/x86/boot/bzImage /k/out/$OUT; cp .config /k/out/$OUT.config
    ls -la /k/out/$OUT; make -s kernelrelease; git log --oneline -1
    echo KBUILD_DONE $OUT'
