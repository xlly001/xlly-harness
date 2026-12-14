# -*- coding: utf-8 -*-
"""CLI/TUI `/dsh` 子命令回归（2026-11-04）。

不依赖真实 DSH：在临时 DSH_HOME 里造 workspace.json + 投影缓存，
验证 status/sessions/preview/未知子命令四个输出路径。
"""
import contextlib
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

HOME = tempfile.mkdtemp(prefix="dsh-cmds-")
os.environ["DSH_HOME"] = HOME
# 预览历史写到 XLLY 数据根：测试必须隔离，别污染真实 data/
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="dsh-cmds-data-")

from xlly_harness.cli import dsh_cmds  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def cap(fn, *a):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a)
    return buf.getvalue()


def seed():
    os.makedirs(os.path.join(HOME, "storages", "session_projcache", "sessions"), exist_ok=True)
    ws = {
        "tables": {"workspaces": {
            "w1": {"title": "默认工作区", "path": "C:/ws",
                   "sessionIds": ["session-aaa", "session-bbb"]},
            "w2": {"title": "另一工作区", "path": "C:/ws2",
                   "sessionIds": ["session-ccc"]},
        }},
    }
    with open(os.path.join(HOME, "storages", "workspace.json"), "w", encoding="utf-8") as f:
        json.dump(ws, f)
    for sid, title, turns in (("session-aaa", "测试会话 A", 2),
                              ("session-bbb", "", 0),
                              ("session-ccc", "第三会话", 1)):
        cache = {
            "record": {
                "rows": {
                    "title": {"val": title},
                    "sessionStats": {"val": {"turns": turns, "steps": turns * 5}},
                    "timeContext": {"val": {"lastMessageTime": 1793725000000}},
                    "turnOutline": {"val": {"turns": [
                        {"turn": 1, "prompt": "第一问", "response": "第一答"},
                        {"turn": 2, "prompt": "第二问", "response": "第二答"},
                    ]}},
                },
            },
        }
        with open(os.path.join(HOME, "storages", "session_projcache", "sessions", sid + ".json"),
                  "w", encoding="utf-8") as f:
            json.dump(cache, f)


def main():
    print("[*] CLI /dsh 子命令（离线）")
    seed()

    print("[1] /dsh status")
    out = cap(dsh_cmds.run, "status")
    check("显示 DSH_HOME", HOME in out, out)
    check("显示会话数量", "3 条" in out, out)

    print("[2] /dsh sessions")
    out = cap(dsh_cmds.run, "sessions", "")
    check("列出标题", "测试会话 A" in out, out)
    check("空标题回退未命名", "未命名" in out, out)
    check("显示轮数", "2轮" in out, out)

    print("[3] /dsh preview")
    out = cap(dsh_cmds.run, "preview", "1")
    check("预览显示问答", "第一问" in out and "第一答" in out, out)
    out2 = cap(dsh_cmds.run, "preview", "no-such")
    check("无效编号给用法", "用法" in out2, out2)

    print("[4a] sessions --json")
    out = cap(dsh_cmds.run, "sessions", "--json")
    try:
        arr = json.loads(out)
        ok = isinstance(arr, list) and len(arr) == 3 and arr[0].get("id")
    except Exception:
        ok = False
    check("sessions --json 输出结构化列表", ok, out[:160])

    print("[4a2] sessions --workspace / --limit")
    out = cap(dsh_cmds.run, "sessions", "--workspace 另一 --json")
    arr = json.loads(out)
    check("按工作区过滤", len(arr) == 1 and arr[0]["id"] == "session-ccc", arr)
    out = cap(dsh_cmds.run, "sessions", "--limit 1 --json")
    arr = json.loads(out)
    check("--limit 限制条数", len(arr) == 1, arr)
    out = cap(dsh_cmds.run, "sessions", "--workspace nope --json")
    check("过滤不到为空列表", json.loads(out) == [], out)

    print("[4b] start/stop/restart 走网关")
    calls = []

    def fake_gw(method, path, timeout=90):
        calls.append((method, path))
        return {"ok": True, "dsh_up": True, "dsh_port": 8804}

    old_gw = dsh_cmds._gateway
    old_wait = dsh_cmds._wait_dsh
    dsh_cmds._gateway = fake_gw
    dsh_cmds._wait_dsh = lambda up, timeout=90: {"dsh_up": True, "dsh_port": 8804}
    try:
        out = cap(dsh_cmds.run, "start", "")
        check("start 调网关并提示就绪", "host 已就绪" in out and "端口 8804" in out, out)
        calls.clear()
        out = cap(dsh_cmds.run, "restart", "")
        check("restart 先 stop 再 start", calls == [("POST", "/api/dsh/stop"),
                                                   ("POST", "/api/dsh/start")], calls)
    finally:
        dsh_cmds._gateway = old_gw
        dsh_cmds._wait_dsh = old_wait

    print("[4] preview --json")
    out = cap(dsh_cmds.run, "preview", "1 --json")
    try:
        doc = json.loads(out)
        ok = doc.get("title") == "测试会话 A" and len(doc.get("items") or []) == 2
    except Exception:
        ok = False
    check("preview --json 输出可解析且含 items", ok, out[:200])

    print("[4b2] preview --regex")
    out = cap(dsh_cmds.run, "preview", "1 --grep 第一|第二 --regex --json")
    doc = json.loads(out)
    check("--regex 命中 2 轮", doc.get("matched") == 2 and doc.get("regex") is True,
          doc.get("matched"))
    out = cap(dsh_cmds.run, "preview", "1 --grep [ --regex --json")
    check("非法正则给提示", "[!!]" in out and "正则无效" in out, out[:120])

    print("[4c] preview 轮次范围")
    out = cap(dsh_cmds.run, "preview", "1 --from 2 --to 2 --json")
    doc = json.loads(out)
    check("--from/--to 只取指定轮次",
          doc.get("from") == 2 and doc.get("to") == 2
          and len(doc.get("items") or []) == 1, doc.get("items"))
    out = cap(dsh_cmds.run, "preview", "1 --to 1 --json")
    doc = json.loads(out)
    check("--to 单边生效", len(doc.get("items") or []) == 1, doc.get("items"))

    print("[4d] preview --grep")
    out = cap(dsh_cmds.run, "preview", "1 --grep 第一问 --json")
    doc = json.loads(out)
    check("--grep 命中匹配轮次", doc.get("matched") == 1
          and len(doc.get("items") or []) == 1, doc.get("matched"))
    out = cap(dsh_cmds.run, "preview", "1 --grep 第一问")
    lines = [ln for ln in out.splitlines() if ln.startswith("…")]
    check("grep 人类可读输出带上下文行", bool(lines), out[-300:])
    out = cap(dsh_cmds.run, "preview", "1 --grep 不存在的词 --json")
    doc = json.loads(out)
    check("--grep 无命中返回空 items", doc.get("items") == [], doc.get("items"))

    print("[4d2] recent / h1 别名")
    _ = cap(dsh_cmds.run, "preview", "1 --to 1")
    out = cap(dsh_cmds.run, "recent")
    check("recent 列出最近预览", "h1." in out and "测试会话 A" in out, out[:200])
    out = cap(dsh_cmds.run, "recent", "--clear")
    check("recent --clear 清空历史", "已清空" in out
          and not os.path.exists(dsh_cmds._hist_file()), out[:120])
    out = cap(dsh_cmds.run, "recent")
    check("清空后 recent 给空态提示", "还没有预览记录" in out, out[:120])
    _ = cap(dsh_cmds.run, "preview", "1 --to 1")
    out = cap(dsh_cmds.run, "preview", "h1 --json")
    doc = json.loads(out)
    check("preview h1 解析到最近会话", doc.get("id") == "session-aaa",
          doc.get("id"))

    print("[4e] export Markdown")
    import tempfile as _tf
    outdir = _tf.mkdtemp(prefix="dsh-exp-")
    target = os.path.join(outdir, "会话.md")
    out = cap(dsh_cmds.run, "export", "1 --out " + target + " --json")
    doc = json.loads(out)
    ok = (doc.get("ok") is True and doc.get("turns") == 2
          and os.path.isfile(target))
    check("export 写出文件并回报轮数", ok, doc)
    body = open(target, encoding="utf-8").read()
    check("导出内容含标题/角色/问答",
          "# 测试会话 A" in body and "**你**" in body and "第一问" in body,
          body[:160])
    body2 = open(target, encoding="utf-8").read()
    check("导出统计头含步骤", "- 步骤: 10" in body2, body2[:220])

    alldir = os.path.join(outdir, "all")
    out = cap(dsh_cmds.run, "export", "--all --out " + alldir + " --json")
    doc = json.loads(out)
    files = doc.get("files") or []
    check("--all 批量导出并去重命名",
          doc.get("ok") is True and len(files) >= 3
          and all(os.path.isfile(f["path"]) for f in files), doc.get("total"))
    out = cap(dsh_cmds.run, "export", "--all --workspace 另一 --out " +
              os.path.join(outdir, "ws") + " --json")
    doc_ws = json.loads(out)
    check("批量导出支持 --workspace 过滤",
          doc_ws.get("total") == 1
          and doc_ws["files"][0]["title"] == "第三会话", doc_ws.get("total"))
    check("批量导出返回总大小", isinstance(doc.get("total_bytes"), int)
          and doc["total_bytes"] > 0, doc.get("total_bytes"))

    out = cap(dsh_cmds.run, "export", "no-such")
    check("无效编号给用法", "用法" in out, out[:80])

    print("[5] sync 参数与输出（monkeypatch 子进程）")
    captured = {}

    class _P:
        returncode = 0
        stdout = json.dumps({"ok": True, "imported": 2, "updated": 1,
                             "skipped": ["a", "b"],
                             "by_workspace": {"wsX": {"imported": 2, "updated": 1, "skipped": 2}},
                             "elapsed_ms": 33}, ensure_ascii=False)
        stderr = ""

    def fake_run(args, **kw):
        captured["args"] = list(args)
        captured["kw"] = kw
        return _P()

    old_importer = dsh_cmds._importer
    old_run = dsh_cmds.subprocess.run
    dsh_cmds._importer = lambda: __file__   # 只要非空即可
    dsh_cmds.subprocess.run = fake_run
    try:
        out = cap(dsh_cmds.run, "sync", "--limit 3 --workspace wsX")
        args = captured.get("args") or []
        check("透传 --workspace/--limit", "--workspace" in args and "wsX" in args
              and "--limit" in args and "3" in args, args)
        check("读取 UTF-8（errors=replace）", captured["kw"].get("encoding") == "utf-8")
        check("摘要含新增/更新/耗时", "新增 2" in out and "耗时 33ms" in out, out)
        check("多工作区明细展示", "wsX: +2/~1/-2" in out, out)
        cap(dsh_cmds.run, "sync", "--all --exclude wsA,wsB")
        check("--exclude 透传 --exclude-workspace",
              "--exclude-workspace" in (captured.get("args") or [])
              and "wsA,wsB" in (captured.get("args") or []), captured.get("args"))
        out3 = cap(dsh_cmds.run, "sync", "--limit 1 --workspace wsX --dry-run")
        check("--dry-run 透传给导入器", "--dry-run" in (captured.get("args") or []))
        check("dry-run 提示不写盘", "演练" in out3 and "未写盘" in out3, out3)
        lc = []
        old_lc = dsh_cmds.cmd_lifecycle
        dsh_cmds.cmd_lifecycle = lambda a: lc.append(a)
        try:
            cap(dsh_cmds.run, "sync", "--limit 1 --restart")
            check("--restart 成功后触发 restart", lc == ["restart"], lc)
        finally:
            dsh_cmds.cmd_lifecycle = old_lc
        out2 = cap(dsh_cmds.run, "sync", "--all --json")
        doc2 = json.loads(out2)
        check("--json 原样输出摘要", doc2.get("imported") == 2)
        check("--all 透传 --all-workspaces", "--all-workspaces" in (captured.get("args") or []))
    finally:
        dsh_cmds._importer = old_importer
        dsh_cmds.subprocess.run = old_run

    print("[6] 未知子命令")
    out = cap(dsh_cmds.run, "wat", "")
    check("给用法提示", "用法" in out, out)

    print("\\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("CLI /dsh 子命令测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
