#!/bin/bash
# denc.sh: encoding checks for the types that the series touches
cd /ceph/build
export LD_LIBRARY_PATH=/ceph/build/lib
D=bin/ceph-dencoder
echo "== types"
$D list_types 2>/dev/null | grep -E "^(MClientCaps|MClientReply|InodeStat|inode_t|InodeStore|InodeStoreBare|CInode)" | tr '\n' ' '; echo
for t in MClientCaps MClientReply "inode_t<std::allocator>" InodeStore InodeStoreBare; do
  n=$($D type "$t" count_tests 2>/dev/null)
  fail=0
  for i in $(seq 1 ${n:-0}); do
    $D type "$t" select_test $i dump_json > /tmp/a.json 2>/dev/null
    $D type "$t" select_test $i encode decode dump_json > /tmp/b.json 2>/dev/null
    cmp -s /tmp/a.json /tmp/b.json || fail=$((fail+1))
    # the encoding is stable: encode, decode and encode again
    $D type "$t" select_test $i encode export /tmp/c.bin 2>/dev/null
    $D type "$t" select_test $i encode decode encode export /tmp/d.bin 2>/dev/null
    cmp -s /tmp/c.bin /tmp/d.bin || fail=$((fail+1))
  done
  echo "round trip $t: $n generated instances, $fail failures"
done
echo "== immutable in the dump of inode_t"
$D type "inode_t<std::allocator>" select_test 1 dump_json 2>/dev/null | grep -c '"immutable"'
echo "== objects of older versions from ceph-object-corpus"
C=/ceph/ceph-object-corpus/archive
ls $C 2>/dev/null | tail -3 | tr '\n' ' '; echo
for t in MClientCaps MClientReply "inode_t<std::allocator>" InodeStore; do
  ok=0; bad=0
  for f in $C/*/objects/$t/*; do
    [ -f "$f" ] || continue
    if $D type "$t" import "$f" decode dump_json >/dev/null 2>&1; then ok=$((ok+1)); else bad=$((bad+1)); echo "  cannot decode $f"; fi
  done
  echo "corpus $t: $ok decoded, $bad failed"
done
