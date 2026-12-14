# -*- coding: utf-8 -*-
"""[D1.2] 便携接力端到端演示（≤5 分钟、离线、可复现）。

场景：设备 A 建会话/写文件/记记忆 -> 同步到 U 盘 -> 设备 B 从 U 盘恢复 -> 继续同一会话。
复用 D2 评测轨道（mock provider 8901 + 真实 agent 循环 + 真实工具），
同步复用 D1.3 sync_verify 的离线合并内核（语义与产品引擎 xlly_data_sync.py 对齐）。
零网络、不调真实模型；证据 JSON 写 `docs/evidence/portability/`。

用法：
    python scripts/demo_portability.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

sys.path.insert(0, os.path.join(ROOT, "scripts"))
from sync_verify import run_sync, scan  # noqa: E402  （语义对齐产品引擎）

EVID_DIR = os.path.join(ROOT, "docs", "evidence", "portability")
MOCK_PORT = 8901
MOCK_BASE = "http://127.0.0.1:%d/v1" % MOCK_PORT
BACKEND_PORT = 8765

FAILS = []


def say(m):
    print(m)


def check(name, cond, detail=""):
    say("  [%s] %s%s" % ("ok" if cond else "!!", name,
                         ("：" + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def start_mock():
    from evals import mock_provider
    srv = mock_provider.HTTPServer(("127.0.0.1", MOCK_PORT), mock_provider.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    urllib.request.urlopen(MOCK_BASE + "/health", timeout=5).read()


def write_mock_config(data_root: str):
    with open(os.path.join(data_root, "config.toml"), "w", encoding="utf-8") as f:
        f.write('provider = "openai"\n[openai]\nbase_url = "%s"\n'
                'api_key = "mock-key"\nmodel = "gpt-4o-mini"\n'
                '[server]\nrate_per_min = 100000\n'
                '[permission]\nlevel = "full"\n[files]\ndiff_preview = false\n'
                % MOCK_BASE)


def device_env(data_root: str) -> dict:
    env = dict(os.environ)
    env.update({"XLLY_DATA": data_root, "XLLY_PARENT_PID": str(os.getpid()),
                "XLLY_API_KEY": "mock-key", "OPENAI_BASE_URL": MOCK_BASE,
                "PYTHONPATH": ROOT + os.pathsep + env.get("PYTHONPATH", ""),
                "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    return env


def start_backend(data_root: str, env: dict):
    proc = subprocess.Popen(
        [sys.executable, "-m", "xlly_harness.server.app"],
        cwd=data_root, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            urllib.request.urlopen(
                "http://127.0.0.1:%d/health" % BACKEND_PORT, timeout=1).read()
            return proc
        except Exception:
            time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("后端 %d 未就绪" % BACKEND_PORT)


def cli_run(data_root: str, env: dict, prompt: str, session: str, timeout=120):
    r = subprocess.run(
        [sys.executable, "-m", "xlly_harness.cli.repl", "run",
         "-p", prompt, "--session", session],
        capture_output=True, text=True, timeout=timeout,
        cwd=data_root, env=env, encoding="utf-8", errors="replace")
    return r


def session_files(data_root: str, session: str) -> list:
    sdir = os.path.join(data_root, "sessions", "default")
    if not os.path.isdir(sdir):
        return []
    return [os.path.join(sdir, f) for f in os.listdir(sdir) if session in f]


def main() -> int:
    os.makedirs(EVID_DIR, exist_ok=True)
    t0 = time.time()
    steps = []
    base = tempfile.mkdtemp(prefix="xlly-portability-")
    A = os.path.join(base, "devA")
    USB = os.path.join(base, "usb")
    B = os.path.join(base, "devB")
    for d in (A, USB, B):
        os.makedirs(d)

    say("== D1.2 便携接力端到端演示 ==")
    say("[0] 起 mock provider（8901）")
    start_mock()
    steps.append({"step": 0, "name": "mock provider", "ok": True})

    # ── 设备 A：建会话 / 写文件 / 记忆 ──
    say("[1] 设备 A：建会话（mock 后端 8765）+ 用户放置笔记文件")
    write_mock_config(A)
    os.makedirs(os.path.join(A, "notes"), exist_ok=True)
    with open(os.path.join(A, "notes", "handoff.txt"), "w", encoding="utf-8") as f:
        f.write("便携接力 关键字由设备 A 写入，待设备 B 恢复继续。")
    envA = device_env(A)
    backA = start_backend(A, envA)
    try:
        ra = cli_run(A, envA, "把 便携接力 作为本会话关键字记下来",
                     session="port-demo")
        say("   A 会话 rc=%s 回显尾：%s" % (ra.returncode,
                                          (ra.stdout or "").replace("\n", " ")[-120:]))
    finally:
        backA.terminate()
        try:
            backA.wait(timeout=5)
        except Exception:
            pass
    sA = session_files(A, "port-demo")
    noteA = os.path.join(A, "notes", "handoff.txt")
    okA = ra.returncode == 0 and sA and os.path.exists(noteA)
    check("A 建会话（sessions/default/port-demo.json）+ 笔记文件", okA,
          "rc=%s session_files=%s" % (ra.returncode, len(sA)))
    steps.append({"step": 1, "name": "设备 A 建会话/写文件", "ok": okA,
                  "rc": ra.returncode, "session_files": len(sA)})

    # ── A -> U 盘同步 ──
    say("[2] 同步：设备 A -> U 盘")
    rA2U = run_sync(A, USB)
    usb_sess = [f for f in
                os.listdir(os.path.join(USB, "sessions", "default"))
                if "port-demo" in f] if os.path.isdir(os.path.join(USB, "sessions", "default")) else []
    check("A->U 盘：会话/notes 同步到 U 盘",
          os.path.exists(os.path.join(USB, "notes", "handoff.txt")) and usb_sess,
          "actions=%s conflicts=%s usb_sessions=%s" % (
              rA2U["actions"], len(rA2U["conflicts"]), len(usb_sess)))
    steps.append({"step": 2, "name": "A->U 盘同步", "ok": bool(usb_sess),
                  "actions": rA2U["actions"]})

    # ── U 盘 -> 设备 B：恢复 ──
    say("[3] 同步：U 盘 -> 设备 B（恢复）")
    rU2B = run_sync(USB, B)
    sB_pre = session_files(B, "port-demo")
    noteB = os.path.join(B, "notes", "handoff.txt")
    check("U 盘->B：B 恢复会话文件 + notes",
          sB_pre and os.path.exists(noteB), "sessions=%s" % len(sB_pre))
    steps.append({"step": 3, "name": "U 盘->B 恢复", "ok": bool(sB_pre and noteB)})

    # ── 设备 B：继续同一会话 ──
    say("[4] 设备 B：继续会话 port-demo（回显关键字）")
    write_mock_config(B)
    envB = device_env(B)
    backB = start_backend(B, envB)
    try:
        rb = cli_run(B, envB, "继续本会话：回显上一台设备记录的 关键字",
                     session="port-demo")
        say("   B 续会话 rc=%s 回显尾：%s" % (rb.returncode,
                                          (rb.stdout or "").replace("\n", " ")[-120:]))
    finally:
        backB.terminate()
        try:
            backB.wait(timeout=5)
        except Exception:
            pass
    okB = rb.returncode == 0
    sess_json = os.path.join(B, "sessions", "default", "port-demo.json")
    sess_has_a_text = False
    if os.path.exists(sess_json):
        try:
            with open(sess_json, encoding="utf-8") as f:
                sess_has_a_text = "便携接力" in f.read()
        except Exception:
            sess_has_a_text = False
    check("B 恢复后继续会话成功（同一 --session 接力）", okB and sess_has_a_text,
          "rc=%s 会话含 A 关键字=%s" % (rb.returncode, sess_has_a_text))
    steps.append({"step": 4, "name": "设备 B 继续会话", "ok": okB and sess_has_a_text,
                  "rc": rb.returncode})

    elapsed = time.time() - t0
    check("全程 ≤5 分钟（%d 秒）" % round(elapsed), elapsed <= 300)

    result = {"date": "2026-10-23", "version": "0.40.0",
              "mode": "offline-mock", "elapsed_s": round(elapsed, 1),
              "passed": all(s.get("ok", True) for s in steps)
                       and not FAILS,
              "fails": list(FAILS), "steps": steps,
              "data_roots": {"devA": A, "usb": USB, "devB": B}}
    with open(os.path.join(EVID_DIR, "PORTABILITY.json"), "w",
              encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    shutil.rmtree(base, ignore_errors=True)
    say("\n%s（demo_portability：%d 秒，失败 %s）" % (
        "通过" if not FAILS else "失败", round(elapsed), FAILS))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    import threading
    sys.exit(main())
