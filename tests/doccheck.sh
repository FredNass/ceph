#!/bin/bash
# doccheck.sh: build doc/cephfs/immutable.rst (and client-auth.rst, for the cross references) with sphinx
set -e
python3.12 -m venv /tmp/sv >/dev/null
/tmp/sv/bin/pip install -q sphinx >/dev/null 2>&1
rm -rf /tmp/sd && mkdir -p /tmp/sd/cephfs
cp /ceph/doc/cephfs/immutable.rst /ceph/doc/cephfs/client-auth.rst /tmp/sd/cephfs/
printf 'project = "check"\nextensions = []\n' > /tmp/sd/conf.py
printf 'check\n=====\n\n.. toctree::\n\n   cephfs/immutable\n   cephfs/client-auth\n' > /tmp/sd/index.rst
/tmp/sv/bin/sphinx-build -q -b html /tmp/sd /tmp/so 2>&1 | grep -v "^$" > /tmp/sphinx.log || true
echo "warnings in immutable.rst: $(grep -c 'immutable.rst' /tmp/sphinx.log)"
grep 'immutable.rst' /tmp/sphinx.log || true
echo "warnings about the cephfs-immutable label: $(grep -c 'cephfs-immutable' /tmp/sphinx.log)"
echo "other warnings (client-auth.rst refers to pages that are not in this build): $(grep -vc 'immutable' /tmp/sphinx.log)"
ls -la /tmp/so/cephfs/immutable.html | awk '{print $5, $9}'
python3 - <<'PY'
import re,html
t=open('/tmp/so/cephfs/immutable.html').read()
body=re.search(r'<div class="body" role="main">(.*?)<div class="sphinxsidebar"',t,re.S).group(1)
txt=html.unescape(re.sub(r'<[^>]+>','',body))
print(re.sub(r'\n\s*\n+','\n',txt)[:900])
PY
