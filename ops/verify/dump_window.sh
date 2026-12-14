#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib
export PYTHONPATH=$HOME/xlly-harness
$PREFIX/bin/python3 - <<'PY'
import json, os
p = os.path.expanduser('~/.xlly_harness/token_stats.json')
d = json.load(open(p))
print('updated =', d.get('updated'))
win = d.get('recent') or []
print('window len =', len(win))
n = len(win)
# 分段统计：按 20 条一段，看 miss 集中在哪
seg = 20
for i in range(0, n, seg):
    chunk = win[i:i+seg]
    hit = sum(x[0] for x in chunk); miss = sum(x[1] for x in chunk)
    tot = hit + miss
    rate = (hit/tot*100.0) if tot else 0.0
    print(f'  [{i:3d}-{i+len(chunk)-1:3d}] hit={hit:9d} miss={miss:7d} rate={rate:5.1f}%')
# 最后 30 条（当前判定窗口）单独看
last30 = win[-30:]
hit = sum(x[0] for x in last30); miss = sum(x[1] for x in last30)
tot = hit + miss
print('last30: hit=%d miss=%d rate=%.1f%%' % (hit, miss, (hit/tot*100.0) if tot else 0))
# 逐条看 last 30 里 miss>0 的条目（相对窗口末尾的位置）
print('last30 nonzero-miss entries (idx_from_end, hit, miss):')
for j, x in enumerate(last30):
    if x[1] > 0:
        print('  -%d: hit=%d miss=%d' % (len(last30)-j, x[0], x[1]))
tot = d.get('total') or {}
print('total: calls=%s hit=%s miss=%s' % (tot.get('calls'), tot.get('cache_hit'), tot.get('cache_miss')))
PY
