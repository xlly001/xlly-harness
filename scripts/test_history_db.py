# -*- coding: utf-8 -*-
"""验证会话历史的 SQLite 层：导入 / 读取 / 增量 / 统计。"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.storage import history_db as H   # noqa: E402
from xlly_harness.storage import sessions as S     # noqa: E402

print("=== 导入前 ===")
st = H.stats()
print("  库文件 :", st["path"])
print("  大小   :", st["size"], "字节")
print("  消息数 :", st["messages"])

print()
print("=== 把现有 JSON 会话迁进 DB ===")
t0 = time.time()
n_sess, n_msg = H.import_all()
dt = time.time() - t0
print("  会话数 :", n_sess)
print("  消息数 :", n_msg)
print("  耗时   : %.3fs" % dt)

print()
print("=== 导入后统计 ===")
st = H.stats()
print("  库大小 :", st["size"], "字节")
print("  会话数 :", st["sessions"])
print("  消息数 :", st["messages"])

print()
print("=== 读一个大会话（对比 JSON / DB）===")
ws, sn = "default", "chat-1002-2001"
json_path = S._path(ws, sn)
t0 = time.time()
jh = S.load(ws, sn) or []
t_json = time.time() - t0
t0 = time.time()
dh = H.load_messages(ws, sn)
t_db = time.time() - t0
print("  JSON：%d 条，耗时 %.4fs" % (len(jh), t_json))
print("  DB  ：%d 条，耗时 %.4fs" % (len(dh), t_db))

print()
print("=== 增量读取（只要最近 5 条）===")
t0 = time.time()
tail = H.load_messages(ws, sn, limit=5, order="desc")
t_tail = time.time() - t0
print("  取到 %d 条，耗时 %.4fs" % (len(tail), t_tail))
for m in tail[-3:]:
    c = str(m.get("content") or "").replace("\n", " ")[:70]
    print("    [%s] %s" % (m.get("role"), c))

print()
print("=== 幂等验证（再导一次不应翻倍）===")
before = H.count(ws, sn)
H.import_all()
after = H.count(ws, sn)
print("  导入前 %d 条 -> 再导一次后 %d 条  %s"
      % (before, after, "[ok] 没有重复" if before == after else "[!!] 出现重复！"))
