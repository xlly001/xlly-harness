#!/usr/bin/env python3
r"""日志常驻句柄测试（纯函数，不起服务）。

由来（2026-10-05）：`logger._write` 原来每写一行都 `open(..., "a")` + write + close，
Windows 上实测 **3.21ms/行**，而日志在热路径上（每次事件发布、每次请求、每个工具调用、
以及 SSE 推送）。改成句柄常驻后 **0.055ms/行**（约 58x）。

本测试锁住改动的三条关键性质：
  1) 句柄确实被复用（对象身份不变）—— 这才是"快"的来源；
  2) 每次写完 flush —— 保留"立刻可见"的语义（别的进程/接口读文件能马上看到）；
  3) 轮转时句柄是**开着**的，必须先关掉才能改名（Windows 不能重命名被打开的文件），
     且轮转后新文件只含新内容。

用法：python tests/logger_handle_test.py
"""
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
# 必须在 import logger 之前定好数据目录（_LOG_DIR 在导入时确定）
_TMP = tempfile.mkdtemp(prefix="xllyloghandle-")
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_TEST"] = "1"

from xlly_harness import logger as L  # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


LOG = os.path.join(_TMP, "logs", "xlly.log")


def read_log():
    with io.open(LOG, encoding="utf-8") as f:
        return f.read()


# 1) 句柄复用：连写两次，句柄对象必须是同一个
L.info("first")
f1 = L._FH["f"]
L.info("second")
f2 = L._FH["f"]
check("句柄被复用（同一个对象）", f1 is not None and f1 is f2,
      "f1=%r f2=%r" % (f1, f2))

# 2) 立即可见：不用关闭句柄，另开一个读取方就能看到刚写的内容
L.info("visible-now")
txt = read_log()
check("每次写完 flush（外部读取立刻可见）", "visible-now" in txt, txt[-120:])

# 3) 轮转：把文件撑过 _MAX_SIZE，再写一行
L.info("before-rotate")
with open(LOG, "a", encoding="utf-8") as pad:
    pad.write("x" * (L._MAX_SIZE + 1024) + "\n")
L.info("after-rotate")
archived = [f for f in os.listdir(os.path.dirname(LOG))
            if f.startswith("xlly-") and f.endswith(".log")]
check("轮转产生了归档文件（句柄开着也能改名）", len(archived) >= 1, str(archived))
after = read_log()
check("轮转后的新文件只含新内容", "after-rotate" in after and "before-rotate" not in after,
      after[:120])
check("轮转后句柄被重开并继续可用", L._FH["f"] is not None and not L._FH["f"].closed)

# 4) 归档文件里应是旧内容
if archived:
    with io.open(os.path.join(os.path.dirname(LOG), archived[0]), encoding="utf-8") as f:
        old = f.read()
    check("归档文件保留了旧内容", "before-rotate" in old)

# 5) 关闭后再写：应能自动重开（句柄被外部关掉的恢复能力）
L._close_handle()
check("关闭后句柄为空", L._FH["f"] is None)
L.info("after-close")
check("关闭后再次写入会自动重开", L._FH["f"] is not None and "after-close" in read_log())

L._close_handle()

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)