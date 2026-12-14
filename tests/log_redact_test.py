# -*- coding: utf-8 -*-
"""回合日志与密钥脱敏（logger.redact / logger.turn / logger.prune_turns）回归测试。

覆盖：
  A. redact：sk- / adm- / Authorization: Bearer / api_key=… 四类凭据都抹掉，
     普通文本与"只提到 token 一词但没有值"的文本原样返回
  B. turn()：一次调用**恰好**一行合法 JSON、UTF-8 可解、kind 与字段完整
  C. 落盘不含明文密钥（单条记录 + 整文件回读）
  D. config.LOG_TURN_FILE = False 时一个字节都不写
  E. prune_turns(days=0) 删旧留新（旧文件按文件名日期判定）
  F. 默认开关：LOG_PERSIST_THOUGHTS 默认 False（老用户行为不变）

隔离：进程启动时就把 XLLY_DATA 指到临时目录，并把 logger 的 log_dir()
指过去 —— **全程不碰真实 data/logs**。

用法：python tests/log_redact_test.py
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

# 必须在 import config/logger 之前定好数据目录（ROOT_DIR 在导入时确定）
_TMP = tmpdir("logredact")
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_TEST"] = "1"

from xlly_harness import config, logger as L  # noqa: E402

LOGS = os.path.join(_TMP, "logs")
os.makedirs(LOGS, exist_ok=True)
# 关键隔离：回合日志系列只走 log_dir()，把它指到临时目录
L.log_dir = lambda: LOGS
# 别让"每进程每天一次"的自动清理干扰用例
L._PRUNE_ONCE["day"] = None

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


KEY = "sk-abc123def456ghi789jklmn"
ADM = "adm-9f8e7d6c5b4a3210ff"

print("=== A) redact 抹凭据 ===")
check_true("sk- 开头被抹掉", KEY not in L.redact("key=" + KEY),
           L.redact("key=" + KEY))
check_true("adm- 开头被抹掉", ADM not in L.redact("凭据 " + ADM + " 已写入"),
           L.redact("凭据 " + ADM + " 已写入"))
_ab = L.redact("Authorization: Bearer abc123XYZ789")
check_true("Authorization: Bearer 被抹掉", "abc123XYZ789" not in _ab, _ab)
check_true("api_key= 值被抹掉", "hunter2" not in L.redact("api_key=hunter2"),
           L.redact("api_key=hunter2"))
check_true("apikey: 值被抹掉", "hunter2" not in L.redact('"apikey": "hunter2"'),
           L.redact('"apikey": "hunter2"'))
check_true("token= 值被抹掉", "hunter2" not in L.redact("token=hunter2"),
           L.redact("token=hunter2"))
check_true("password: 值被抹掉", "hunter2" not in L.redact("password: hunter2"),
           L.redact("password: hunter2"))
check_true("passwd= 值被抹掉", "hunter2" not in L.redact("passwd=hunter2"),
           L.redact("passwd=hunter2"))
check_true("secret 值被抹掉", "hunter2" not in L.redact('"secret": "hunter2"'),
           L.redact('"secret": "hunter2"'))
check_true("JSON 里的 api_key 值被抹掉",
           "hunter2" not in L.redact('{"api_key": "hunter2"}'),
           L.redact('{"api_key": "hunter2"}'))
check("普通文本原样", L.redact("工具 run_shell 成功 (12ms)，无凭据"),
      "工具 run_shell 成功 (12ms)，无凭据")
check("只有 token 一词（无值）原样", L.redact("token 数量已用尽"),
      "token 数量已用尽")
check("空串原样", L.redact(""), "")
check_true("None 不抛且返回字符串", isinstance(L.redact(None), str), L.redact(None))

print()
print("=== B) turn() 一次调用一行 JSON ===")
TP = L.turn_file_path()
check_true("turn_file_path 落在临时日志目录", TP.startswith(LOGS), TP)
check_true("文件名是 turns-YYYYMMDD.jsonl",
           os.path.basename(TP).startswith("turns-")
           and os.path.basename(TP).endswith(".jsonl"), TP)
check("turn() 写入返回 True",
      L.turn("thought", session="s1", step=1, text="先想一下"), True)
check("turn() 第二条也 True",
      L.turn("tool_call", tool="run_shell", dur_ms=12, ok=True,
             args_preview="ls -la"), True)

with open(TP, "rb") as f:
    raw = f.read()
txt = raw.decode("utf-8")           # UTF-8 可解，否则这里就抛了
lines = [x for x in txt.splitlines() if x.strip()]
check("行数 == 调用次数", len(lines), 2)
recs = [json.loads(x) for x in lines]
check("kind 依次正确", [r["kind"] for r in recs], ["thought", "tool_call"])
check("字段 step 保留", recs[0].get("step"), 1)
check("字段 session 保留", recs[0].get("session"), "s1")
check("字段 text 保留", recs[0].get("text"), "先想一下")
check("字段 tool 保留", recs[1].get("tool"), "run_shell")
check("字段 ok 保留", recs[1].get("ok"), True)
check("字段 dur_ms 保留", recs[1].get("dur_ms"), 12)
check_true("每条都有 ts", all(r.get("ts") for r in recs), recs)

print()
print("=== C) 落盘不带明文密钥 ===")
L.turn("tool_call", tool="set_config", session="s1", step=2,
       args_preview='{"api_key": "%s"}' % KEY,
       note="Authorization: Bearer " + ADM)
whole = open(TP, encoding="utf-8").read()
last = json.loads(whole.strip().splitlines()[-1])
check_true("最后一条里没有 sk- 明文", KEY not in json.dumps(last, ensure_ascii=False),
           last)
check_true("最后一条已抹成 ***", "***" in json.dumps(last, ensure_ascii=False),
           last)
check_true("整文件不含 sk- 明文", KEY not in whole)
check_true("整文件不含 adm- 明文", ADM not in whole)

print()
print("=== D) LOG_TURN_FILE=False 一个字节都不写 ===")
before = os.path.getsize(TP)
config.LOG_TURN_FILE = False
check("turn() 返回 False", L.turn("thought", text="不该落盘"), False)
config.LOG_TURN_FILE = True
check("文件大小未变", os.path.getsize(TP), before)
check_true("内容里也没有那条",
           "不该落盘" not in open(TP, encoding="utf-8").read())

print()
print("=== E) prune_turns 删旧留新 ===")
check("默认保留期不删今天", L.prune_turns(), 0)
old1 = os.path.join(LOGS, "turns-20000101.jsonl")
old2 = os.path.join(LOGS, "turns-20200101.jsonl")
for p in (old1, old2):
    with open(p, "w", encoding="utf-8") as f:
        f.write('{"ts":"2000-01-01T00:00:00","kind":"thought","text":"旧"}\n')
check_true("prune 前旧文件在", os.path.exists(old1) and os.path.exists(old2))
check("days=0 删掉 2 个旧文件", L.prune_turns(days=0), 2)
check("旧文件已不在", os.path.exists(old1) or os.path.exists(old2), False)
check_true("今天的文件还在", os.path.exists(TP), TP)
check_true("今天文件仍可读", len(open(TP, encoding="utf-8").readlines()) > 0)

# 保留期边界：14 天保留 -> 15 天前的删、3 天前的留（按文件名日期判定）
from datetime import datetime, timedelta  # noqa: E402
_d15 = (datetime.now() - timedelta(days=15)).strftime("%Y%m%d")
_d3 = (datetime.now() - timedelta(days=3)).strftime("%Y%m%d")
f15 = os.path.join(LOGS, "turns-%s.jsonl" % _d15)
f3 = os.path.join(LOGS, "turns-%s.jsonl" % _d3)
for p in (f15, f3):
    with open(p, "w", encoding="utf-8") as f:
        f.write('{"ts":"x","kind":"thought","text":"旧"}\n')
check("保留 14 天：15 天前的被删", L.prune_turns(), 1)
check("3 天前的被保留", os.path.exists(f3), True)
check("15 天前的已删", os.path.exists(f15), False)

print()
print("=== G) 主日志同样脱敏（文件 + 内存缓冲）===")
L.info("冒烟 key=" + KEY, tag="smoke", args_preview="Authorization: Bearer " + ADM)
with open(L.log_file(), encoding="utf-8") as _f:
    _mtxt = _f.read()
check_true("主日志文件不含 sk- 明文", KEY not in _mtxt)
check_true("主日志文件不含 adm- 明文", ADM not in _mtxt)
check_true("内存缓冲（/log tail 读它）不含明文",
           all(KEY not in json.dumps(_r, ensure_ascii=False) for _r in L.tail(50)))
L.clear_buffer()

print()
print("=== F) 默认开关（老用户行为不变）===")
check("LOG_PERSIST_THOUGHTS 默认 False", config.LOG_PERSIST_THOUGHTS, False)
check("LOG_PERSIST_TOOLS 默认 True", config.LOG_PERSIST_TOOLS, True)
check("LOG_TURN_FILE 默认 True", config.LOG_TURN_FILE, True)
check_true("log_dir() 可公开调用", isinstance(L.log_dir(), str))

L._close_turn_handle()
L._close_handle()
shutil.rmtree(_TMP, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("log_redact 测试全部通过")
