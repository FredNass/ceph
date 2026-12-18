#!/bin/bash
# vstart-up.sh: (re)create an isolated vstart cluster from /root/cephfs-immutable/ceph/build
# in the container "cephimm-vstart", on the private podman network "cephimm".
# The cluster runs as the unprivileged user "tester" (sudo without password), which is
# what the qa tests expect: they tell root from non-root with sudo.
IMG=localhost/ceph-build:wip-cephfs-immutable.centos9
podman network exists cephimm || podman network create cephimm >/dev/null
podman rm -f cephimm-vstart >/dev/null 2>&1
podman run -d --name cephimm-vstart --hostname vstart --network cephimm \
  --memory 12g --memory-swap 12g --cpus 10 --pids-limit 8192 \
  --device /dev/fuse --cap-add SYS_ADMIN --cap-add LINUX_IMMUTABLE --cap-add NET_ADMIN --cap-add AUDIT_WRITE \
  --sysctl net.ipv4.ip_forward=1 --security-opt unmask=/proc/sys --security-opt label=disable \
  -v /root/cephfs-immutable/ceph:/ceph -w /ceph/build $IMG sleep infinity >/dev/null
podman exec cephimm-vstart bash -c '
  set -e
  for i in 1 2 3; do dnf install -y -q e2fsprogs sudo iproute iptables-nft nftables attr psmisc fuse3 python3.12 python3.12-pip >/dev/null 2>&1 && break; sleep 5; done
  useradd -m -u 1000 tester
  echo "tester ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/tester
  grep -qs "^user_allow_other" /etc/fuse.conf || echo user_allow_other >> /etc/fuse.conf
  cd /ceph/build
  ../src/stop.sh >/dev/null 2>&1 || true
  rm -rf out dev asok ceph.conf keyring vstart_environment.sh vstart.log
  chown tester /ceph/build
  IP=$(hostname -i | awk "{print \$1}")
  sudo -u tester -H env IP=$IP bash -c "cd /ceph/build && MON=1 OSD=3 MDS=3 MGR=1 FS=1 ../src/vstart.sh -n -x -i \$IP --without-dashboard \
    -o \"osd_memory_target = 1073741824\" -o \"mds_cache_memory_limit = 536870912\" \
    -o \"debug_mds = 10\" -o \"debug_client = 10\" -o \"mon_allow_pool_delete = true\" > /ceph/build/vstart.log 2>&1"
  bin/ceph -s
'
