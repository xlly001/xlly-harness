# -*- coding: utf-8 -*-
"""CKG（项目代码本地向量检索）离线回归测试。

覆盖：
  A. 外传探针自检：证明「只要不走本地，_remote_embed 就会被调用」——
     否则下面的「零调用」断言是空的，测了等于没测。
  B. 切块：Python 走 AST（函数/类/方法各自成块，带签名与 docstring），
     非 Python 与语法坏掉的文件走行块兜底；目录/扩展名白名单生效。
  C. 建库 + 检索：全程 _remote_embed 零调用（源码不外传）。
  D. 增量：内容没变 -> files_indexed == 0；改了 -> 只重索引那一个文件；
     改回去 -> 库中向量数与清单块数一致（旧块没有残留成幽灵命中）。
  E. 删除的源文件 -> 它的块被清掉。
  F. clear 删干净（清单 + 向量），之后检索 0 命中。
  G. 防御：目录不存在、工具层、CLI 都不抛异常。

隔离：把 config.ROOT_DIR 指到本测试的临时目录（向量库、清单都落在那里），
并把嵌入缓存文件也挪过去 —— 绝不碰用户的真实数据目录。
"""
import contextlib
import io
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness import config  # noqa: E402
from xlly_harness.llm import embeddings as EMB  # noqa: E402
from xlly_harness.storage import sqlite_conn  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-46s %-14r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-46s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


# ── 隔离：先彻底清掉上次运行的残留 ─────────────────────────────
# 必须清：清单留着的话，第一次 build 就会「全部跳过」，
# 增量断言（files_indexed == 0）会在首建时误判成通过/失败。
TMP = tmpdir("ckg")
sqlite_conn.close_all()
shutil.rmtree(TMP, ignore_errors=True)
DATA = os.path.join(TMP, "data")
SRC = os.path.join(TMP, "src")
os.makedirs(DATA, exist_ok=True)
os.makedirs(SRC, exist_ok=True)

config.ROOT_DIR = DATA                              # 向量库/清单都落在临时目录
EMB.CACHE_FILE = os.path.join(DATA, "embed_cache.json")
EMB._CACHE = {}

from xlly_harness.ckg import build as ckg_build  # noqa: E402
from xlly_harness.ckg import chunker  # noqa: E402
from xlly_harness.ckg import clear as ckg_clear  # noqa: E402
from xlly_harness.ckg import manifest_path, query as ckg_query  # noqa: E402
from xlly_harness.ckg import status as ckg_status, store as ckg_store  # noqa: E402


def wf(rel, text):
    p = os.path.join(SRC, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


# ── 夹具源码树 ─────────────────────────────────────────────────
A_PY = ('"""工具函数集合。"""\n'
        '\n'
        '\n'
        'def add(a, b):\n'
        '    """两数相加。"""\n'
        '    return a + b\n'
        '\n'
        '\n'
        'class Greeter:\n'
        '    """打招呼。"""\n'
        '\n'
        '    def greet(self, who):\n'
        '        """向 who 问好。"""\n'
        '        return "hello " + who\n')
B_PY = ('import asyncio\n'
        '\n'
        '\n'
        'async def fetch_items(url):\n'
        '    """异步取数据。"""\n'
        '    return url\n'
        '\n'
        '\n'
        'def _helper():\n'
        '    return 1\n')
APP_JS = ('function renderBanner(text) {\n'
          '  // 渲染横幅\n'
          '  return "<h1>" + text + "</h1>";\n'
          '}\n'
          '\n'
          'module.exports = { renderBanner };\n')
BAD_PY = 'def broken(:\n    pass\n'

wf("pkg/a.py", A_PY)
wf("pkg/b.py", B_PY)
wf("web/app.js", APP_JS)
wf("broken/bad.py", BAD_PY)
wf("notes.md", "# 项目说明\n\n这是一份说明文档。\n")
wf("node_modules/skipme.py", "def should_not_be_indexed():\n    return 1\n")
wf(".hidden/hide.py", "def also_hidden():\n    return 2\n")
with open(os.path.join(SRC, "blob.bin"), "wb") as f:
    f.write(b"\x00\x01\x02" * 10)

# ── A) 外传探针自检 ────────────────────────────────────────────
print("=== A) 外传探针自检（证明探针不是空炮）===")
remote_calls = []


def _boom(text):
    """任何远端嵌入调用都记一笔并炸掉。"""
    remote_calls.append(text)
    raise AssertionError("源码外传")


EMB._remote_embed = _boom

EMB.set_local_only(False)          # 模拟用户的默认状态：非本地优先
try:
    EMB.embed("probe-not-local-唯一串")
except AssertionError:
    pass
check("探针有效：非本地模式确实会调远端", len(remote_calls), 1)
check_true("探针抛的是我们的哨兵断言",
           remote_calls and remote_calls[0] == "probe-not-local-唯一串")
remote_calls.clear()               # 清账，后面的断言就是「绝对零外传」
check_true("自检后回到非本地状态（CKG 必须自己强制本地）",
           EMB.is_local_only() is False)

# ── B) 切块 ────────────────────────────────────────────────────
print()
print("=== B) 切块 ===")
ch = chunker.chunks_for_file(SRC, os.path.join(SRC, "pkg", "a.py"))
names = [c["name"] for c in ch]
kinds = {c["kind"] for c in ch}
check_true("函数 add 成块", "add" in names, names)
check_true("类 Greeter 成块", "Greeter" in names, names)
check_true("方法名带类名前缀", "Greeter.greet" in names, names)
check_true("kind 覆盖 function/class/method",
           {"function", "class", "method"} <= kinds, sorted(kinds))
check_true("每块都有 key/text/start/end",
           all(c["key"] and c["text"] and c["start_line"] <= c["end_line"]
               for c in ch))
check_true("key 形如 relpath:start-end",
           all(c["key"].startswith("pkg/a.py:") and "-" in
               c["key"].rpartition(":")[2] for c in ch),
           [c["key"] for c in ch])
add_c = [c for c in ch if c["name"] == "add"][0]
check_true("块头含函数签名", "def add(a, b)" in add_c["text"], add_c["text"][:60])
check_true("块头含 docstring", "两数相加" in add_c["text"])
check_true("块内含函数体", "return a + b" in add_c["text"])

cb = chunker.chunks_for_file(SRC, os.path.join(SRC, "pkg", "b.py"))
check_true("async def 单独成块",
           any(c["name"] == "fetch_items" and c["kind"] == "async_function"
               for c in cb), [(c["name"], c["kind"]) for c in cb])

cjs = chunker.chunks_for_file(SRC, os.path.join(SRC, "web", "app.js"))
check_true(".js 走行块兜底",
           bool(cjs) and all(c["kind"] == "block" for c in cjs),
           [(c["name"], c["kind"]) for c in cjs])
check_true(".js 块内保留代码", "renderBanner" in cjs[0]["text"])

cbad = chunker.chunks_for_file(SRC, os.path.join(SRC, "broken", "bad.py"))
check_true("语法坏掉的 .py 退回行块",
           bool(cbad) and all(c["kind"] == "block" for c in cbad),
           [c["kind"] for c in cbad])

found = [chunker.rel_posix(SRC, p) for p in chunker.iter_files(SRC)]
check_true("跳过 node_modules", not any("node_modules" in f for f in found), found)
check_true("跳过隐藏目录", not any(".hidden" in f for f in found), found)
check_true("跳过非白名单扩展名 .bin",
           not any(f.endswith(".bin") for f in found), found)
check_true("收录 .md 文本文件", "notes.md" in found, found)
check_true("收录 .py 与 .js",
           {"pkg/a.py", "pkg/b.py", "web/app.js"} <= set(found), found)

# ── C) 建库 + 检索（零外传）────────────────────────────────────
print()
print("=== C) 建库与检索（源码不外传）===")
r1 = ckg_build(root=SRC, name="t1")
check_true("首建成功", r1["ok"], r1)
check_true("首建索引全部文件", r1["files_indexed"] == r1["files_scanned"] > 0, r1)
check_true("首建产出块", r1["chunks"] > 0, r1["chunks"])
check("首建期间零外传调用", len(remote_calls), 0)
check_true("build 结束后 local_only 已还原", EMB.is_local_only() is False)
check_true("清单文件已生成", os.path.isfile(manifest_path("t1")),
           manifest_path("t1"))
st1 = ckg_status("t1")
check("清单块数 == 库中向量数", st1["vectors"], st1["chunks"])
check("清单文件数", st1["files"], r1["files_scanned"])

res = ckg_query("def add(a, b) 两数相加", name="t1", top_k=8)
check_true("检索成功", res["ok"], res.get("error"))
check_true("检索有命中", len(res["hits"]) > 0, len(res["hits"]))
paths = [h["path"] for h in res["hits"]]
check_true("命中包含 pkg/a.py", "pkg/a.py" in paths, paths)
check_true("命中带分数与区块名",
           all(isinstance(h["score"], float) and h["key"] for h in res["hits"]))
check("检索期间零外传调用", len(remote_calls), 0)
check_true("query 结束后 local_only 已还原", EMB.is_local_only() is False)

res_b = ckg_query("async def fetch_items(url) 异步取数据", name="t1", top_k=8)
check_true("命中包含 pkg/b.py",
           "pkg/b.py" in [h["path"] for h in res_b["hits"]],
           [h["path"] for h in res_b["hits"]])
res_js = ckg_query("function renderBanner 渲染横幅", name="t1", top_k=8)
check_true("命中包含 web/app.js",
           "web/app.js" in [h["path"] for h in res_js["hits"]],
           [h["path"] for h in res_js["hits"]])
check_true("默认 top_k 不超过配置值",
           len(ckg_query("def add", name="t1")["hits"]) <= config.CKG_TOP_K)

full = ckg_query("def add(a, b)", name="t1")
small = ckg_query("def add(a, b)", name="t1", max_chars=40)
check_true("max_chars 截断生效",
           small["chars"] < full["chars"] and small["chars"] <= 55,
           (small["chars"], full["chars"]))
check("截断后命中条数（预算只够第一条）", len(small["hits"]), 1)

miss = ckg_query("随便什么", name="nosuch")
check_true("未建库时给提示而不是报错",
           miss["ok"] and miss.get("note") and not miss.get("error"), miss)
check("未建库零命中", len(miss["hits"]), 0)

# ── D) 增量 ────────────────────────────────────────────────────
print()
print("=== D) 增量重建 ===")
r2 = ckg_build(root=SRC, name="t1")
check("二次建库 files_indexed", r2["files_indexed"], 0)
check("二次建库 chunks_indexed", r2["chunks_indexed"], 0)
check("二次建库 skipped == 扫描数", r2["skipped"], r2["files_scanned"])
check("二次建库总块数不变", r2["chunks"], r1["chunks"])
check("二次建库期间零外传调用", len(remote_calls), 0)

wf("pkg/a.py", A_PY + '\n\ndef multiply(a, b):\n    """两数相乘。"""\n    return a * b\n')
r3 = ckg_build(root=SRC, name="t1")
check("改动后只重索引 1 个文件", r3["files_indexed"], 1)
check_true("改动后块数增加", r3["chunks"] > r1["chunks"],
           (r1["chunks"], r3["chunks"]))
res_m = ckg_query("def multiply 两数相乘", name="t1", top_k=8)
check_true("新函数可被检索到",
           any("multiply" in h["name"] for h in res_m["hits"]),
           [(h["name"], round(h["score"], 3)) for h in res_m["hits"]])

wf("pkg/a.py", A_PY)                                # 还原
r4 = ckg_build(root=SRC, name="t1")
check("还原后总块数回到首建值", r4["chunks"], r1["chunks"])
st4 = ckg_status("t1")
check("改回去后库中向量数 == 清单块数（无幽灵残留）", st4["vectors"], st4["chunks"])

# ── E) 源文件被删 ──────────────────────────────────────────────
print()
print("=== E) 源文件删除 ===")
os.remove(os.path.join(SRC, "notes.md"))
r5 = ckg_build(root=SRC, name="t1")
check("清理已删文件数", r5["deleted"], 1)
st5 = ckg_status("t1")
check("清理后向量数 == 清单块数", st5["vectors"], st5["chunks"])
check_true("notes.md 的块已从库中消失",
           all(h["path"] != "notes.md"
               for h in ckg_query("项目说明", name="t1", top_k=20)["hits"]))

# ── F) clear ───────────────────────────────────────────────────
print()
print("=== F) clear ===")
c1 = ckg_clear("t1")
check_true("clear 删掉了向量", c1["vectors_removed"] > 0, c1)
check_true("clear 删掉了清单文件", c1["manifest_removed"], c1)
check_true("清单文件确实不在了", not os.path.isfile(manifest_path("t1")))
after = ckg_query("def add(a, b)", name="t1", top_k=8)
check("clear 之后零命中", len(after["hits"]), 0)
check_true("clear 之后提示未建库", bool(after.get("note")), after.get("note"))
check("clear 期间零外传调用", len(remote_calls), 0)

# ── G) 防御 + 工具层 + CLI ─────────────────────────────────────
print()
print("=== G) 防御、工具层、CLI ===")
bad = ckg_build(root=os.path.join(TMP, "no-such-dir"), name="t1")
check_true("目录不存在时返回错误而不抛",
           (not bad["ok"]) and bool(bad.get("error")), bad.get("error"))
check_true("坏路径 elapsed_ms 也填了", isinstance(bad.get("elapsed_ms"), int))

from xlly_harness.tools import ckg_tools  # noqa: E402
t1 = ckg_tools.ckg_build(path=SRC, name="t2")
check_true("工具 ckg_build 以 [ok] 开头", t1.startswith("[ok] "), t1[:60])
t2 = ckg_tools.ckg_query(text="def add(a, b) 两数相加", name="t2")
check_true("工具 ckg_query 以 [ok] 开头", t2.startswith("[ok] "), t2[:60])
check_true("工具 ckg_query 带行号定位", "pkg/a.py:" in t2)
t3 = ckg_tools.ckg_query(text="   ", name="t2")
check_true("工具 ckg_query 空文本报错以 [错误] 开头",
           t3.startswith("[错误] "), t3)
t4 = ckg_tools.ckg_clear(name="t2")
check_true("工具 ckg_clear 以 [ok] 开头", t4.startswith("[ok] "), t4)

from xlly_harness.cli import ckg_cmds  # noqa: E402


def cli(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ckg_cmds.handle(*args)
    return buf.getvalue()


out = cli("", "")
check_true("空参数打印用法", "/ckg" in out and "build" in out, out[:60])
out = cli("build", SRC)
check_true("CLI build 打印完成", "建库完成" in out, out[:80])
check_true("CLI build 提示总开关关闭与开法",
           "enabled = true" in out, out[-90:])
out = cli("query", "def add(a, b)")
check_true("CLI query 打印 path:start-end 形式命中",
           "pkg/a.py:" in out, out[:120])
out = cli("query", "--top 2 def add(a, b)")
check_true("CLI query 支持 --top", "命中" in out, out[:60])
out = cli("status", "")
check_true("CLI status 打印索引信息", "CKG 索引" in out, out[:60])
out = cli("clear", "")
check_true("CLI clear 打印清除结果", "已清除索引" in out, out[:60])
out = cli("query", "--name 不存在 def add")
check_true("CLI query 未建库给提示", "还没有建库" in out, out[:80])

# ── H) 进度回调与索引名消毒 ───────────────────────────────────
print()
print("=== H) 进度回调与索引名消毒 ===")
seen = []


def _progress(done, total, rel):
    seen.append((done, total, rel))


r6 = ckg_build(root=SRC, name="t3", progress=_progress)
check("progress 每个文件回调一次", len(seen), r6["files_scanned"])
check_true("progress 的 done 是 1..N 且 total 一致",
           [s[0] for s in seen] == list(range(1, r6["files_scanned"] + 1))
           and all(s[1] == r6["files_scanned"] for s in seen), seen)


def _bad_progress(done, total, rel):
    raise RuntimeError("回调自己炸了")


r7 = ckg_build(root=SRC, name="t3", force=True, progress=_bad_progress)
check_true("progress 回调抛异常不影响建库", r7["ok"], r7.get("error"))
check("坏回调下仍全量索引", r7["files_indexed"], r7["files_scanned"])
ckg_clear("t3")

sn = ckg_store.safe_name("../../evil")
check_true("目录穿越的名字被消毒（无路径分隔符）",
           not any(c in sn for c in "/\\") and sn not in ("", ".", ".."), sn)
check_true("消毒后的清单仍在 ckg 目录内",
           os.path.dirname(os.path.abspath(manifest_path("../../evil")))
           == os.path.abspath(os.path.join(config.ROOT_DIR, "ckg")),
           manifest_path("../../evil"))
check("空名字回退 default", ckg_store.safe_name("   "), "default")
check("中文索引名保持可读（不做哈希）", ckg_store.safe_name("项目A"), "项目A")
check_true("中文名互不撞车",
           ckg_store.safe_name("项目A") != ckg_store.safe_name("项目B"))
check_true("全非法字符的名字退化成哈希（不与 default 撞车）",
           ckg_store.safe_name("///") != "default", ckg_store.safe_name("///"))
check("Windows 保留设备名被前缀避开", ckg_store.safe_name("NUL"), "_NUL")
check("safe_name 幂等", ckg_store.safe_name(ckg_store.safe_name("项目A")),
      "项目A")
check_true("store.clear_scope / stats 别名可用",
           ckg_store.clear_scope is ckg_store.clear
           and ckg_store.stats is ckg_store.status)

check("全程零外传（_remote_embed 一次都没被调用）", len(remote_calls), 0)

# ── 收尾 ───────────────────────────────────────────────────────
sqlite_conn.close_all()
shutil.rmtree(TMP, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("ckg 离线测试全部通过")
