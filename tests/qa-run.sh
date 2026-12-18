#!/bin/bash
# qa-run.sh [test...]: run qa tests with vstart_runner inside cephimm-vstart, as the user "tester"
cd /ceph/build
V=$HOME/tv
if [ ! -x $V/bin/python3 ]; then
  python3.12 -m venv --system-site-packages $V
  $V/bin/pip install -q --upgrade pip
  $V/bin/pip install -q 'git+https://github.com/ceph/teuthology.git' IPy 2>&1 | tail -3
fi
source $V/bin/activate
# adjust-ulimits, daemon-helper and stdin-killer, which vstart_runner looks up in $PATH
TBIN=$(python3 -c 'import teuthology, os; print(os.path.join(os.path.dirname(teuthology.__file__), "task/install/bin"))')
chmod +x $TBIN/* 2>/dev/null
export PATH=/ceph/build/bin:$TBIN:$PATH
exec python3 ../qa/tasks/vstart_runner.py --debug "${@:-tasks.cephfs.test_immutable}"
