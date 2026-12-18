#!/bin/bash
# cbuild.sh [ninja targets...] : configure (once) and build ceph in the build container.
# Capped in memory and CPUs: this host also runs lab Ceph daemons.
IMG=localhost/ceph-build:wip-cephfs-immutable.centos9
JOBS=${JOBS:-10}
TARGETS="${*:-vstart ceph-fuse ceph_test_libcephfs ceph-dencoder mount.ceph}"
# --cpuset-cpus limits what nproc reports, hence the jobs of the nested rocksdb build
exec podman run --rm --replace --name cephimm-build --memory 18g --memory-swap 18g \
  --cpuset-cpus 40-51 -v /root/cephfs-immutable/ceph:/ceph:Z -w /ceph $IMG bash -c "
set -e
. /opt/rh/gcc-toolset-13/enable
git config --global --add safe.directory \"*\"
if [ ! -f build/build.ninja ]; then
  ./do_cmake.sh -DWITH_RADOSGW=OFF -DWITH_RBD=OFF -DWITH_KRBD=OFF -DWITH_MGR_DASHBOARD_FRONTEND=OFF \
    -DWITH_LTTNG=OFF -DWITH_BABELTRACE=OFF -DWITH_MANPAGE=OFF -DWITH_SPDK=OFF -DWITH_QATLIB=OFF \
    -DWITH_QATZIP=OFF -DWITH_JAEGER=OFF -DWITH_TESTS=ON -DWITH_SYSTEMD=OFF -DWITH_GRAFANA=OFF \
    -DWITH_CCACHE=OFF -DWITH_SCCACHE=OFF
fi
cd build
# rocksdb is built by a nested ninja with its own jobs: build it alone
ninja -j 1 rocksdb_ext
ninja -k 0 -j $JOBS $TARGETS
echo BUILD_DONE rc=\$?
"
