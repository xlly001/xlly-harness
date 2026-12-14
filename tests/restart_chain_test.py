#!/usr/bin/env python3
"""自重启链路回归（离线、快组级）——独立验证件，不依赖真服务/真模型。

锁住的四类事实（对应 2026-10-22「自重启静默失效」修复）：
  1. env_for_child() 不再把旧 owner 的 XLLY_PARENT_PID 传给子进程，
     同时仍显式钉住 XLLY_DATA / PYTHONUTF8 / PYTHONPATH（别越修越丢）；
  2. 四个平台的重启 launcher 模板：清空/不继承 XLLY_PARENT_PID，
     且把新后端输出重定向到 logs/server.log（原先丢进隐藏控制台黑洞）；
  3. server/app.py 看门狗目标可变（_rearm_parent_watchdog / _watch_parent_pid），
     父进程消失时先 flush + 落一行死因到 logs/server.log 再退出；
  4. 接管路由契约：POST/GET /v1/server/parent -> {"ok":true,"watching":pid}
     / {"watching":pid}，pid<=0 关闭；客户端 adopt_parent/parent_watch 与
     session.resubscribe 公共契约齐全。

端到端行为（真起隔离后端 / 真跑 launcher / 真杀父进程）在
scripts/verify_restart_chain.py，不进快组（耗时 ~2 分钟）。

用法：python tests/restart_chain_test.py
      python tests/run_quick.py 里未登记本文件（有意：端到端另有脚本）。
"""
import inspect
import os
import re
import sys
import tempfile
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 本测试只用隔离数据根：不读/不写真实 data/。必须在 import xlly_harness 前设置。
_SANDBOX = tempfile.mkdtemp(prefix="xlly-restart-chain-test-")
os.environ["XLLY_DATA"] = _SANDBOX
os.environ.pop("XLLY_PARENT_PID", None)

results = []


def rec(name, ok, note=""):
    results.append((name, ok, note))
    print("  [%s] %-52s %s" % ("ok" if ok else "!!", name, note))


def _read(rel):
    try:
        with open(os.path.join(ROOT, rel), "r", encoding="utf-8",
                  errors="replace") as f:
            return f.read()
    except OSError as e:
        return "<MISSING %s: %s>" % (rel, e)


def t1_env_for_child():
    from xlly_harness.platforms import get_platform_adapter
    ad = get_platform_adapter()
    old = os.environ.get("XLLY_PARENT_PID")
    os.environ["XLLY_PARENT_PID"] = "987654"
    try:
        env = ad.env_for_child()
    finally:
        if old is None:
            os.environ.pop("XLLY_PARENT_PID", None)
        else:
            os.environ["XLLY_PARENT_PID"] = old
    rec("env_for_child 不把 XLLY_PARENT_PID 传给子进程",
        "XLLY_PARENT_PID" not in env,
        "key 存在" if "XLLY_PARENT_PID" in env else "已清除")
    # 顺带防「越修越丢」：三样必须显式传下去的仍然在
    ok_pin = (env.get("XLLY_DATA") == ad.get_root_path()
              and env.get("PYTHONUTF8") == "1"
              and os.path.abspath(ad.get_agent_dir()) in (env.get("PYTHONPATH") or ""))
    rec("env_for_child 仍钉住 XLLY_DATA/PYTHONUTF8/PYTHONPATH",
        ok_pin, "XLLY_DATA=%s" % env.get("XLLY_DATA"))


def t2_launcher_templates():
    cases = [
        ("win/launcher.bat", r'set\s+"XLLY_PARENT_PID="'),
        ("linux/launcher.sh", r'unset\s+XLLY_PARENT_PID'),
        ("macos/launcher.sh", r'unset\s+XLLY_PARENT_PID'),
        ("termux/launcher.sh", r'unset\s+XLLY_PARENT_PID'),
    ]
    for rel, clear_re in cases:
        body = _read(os.path.join("xlly_harness", "platforms", rel))
        ok = (re.search(clear_re, body) is not None
              and "server.log" in body)
        rec("%s 清空旧 owner + 重定向 server.log" % rel, ok,
            "clear=%s server.log=%s"
            % (bool(re.search(clear_re, body)), "server.log" in body))
    # Windows 模板必须 ASCII-only（cmd 用 OEM 码页读 bat）
    win = _read(os.path.join("xlly_harness", "platforms", "win",
                             "launcher.bat"))
    non_ascii = [ch for ch in win if ord(ch) > 127]
    rec("win/launcher.bat 保持 ASCII-only", not non_ascii,
        "非 ASCII 字符数=%d" % len(non_ascii))


def t3_launcher_materialized():
    from xlly_harness.platforms import get_platform_adapter
    ad = get_platform_adapter()
    path = ad.ensure_launcher()
    rel_ok = os.path.abspath(path).startswith(os.path.abspath(_SANDBOX))
    body = _read_rel_abs(path)
    unrendered = re.findall(r"@[A-Z_]+@", body)
    ok = (rel_ok and "XLLY_PARENT_PID" in body and "server.log" in body
          and not unrendered)
    rec("ensure_launcher 物化到隔离根且占位符全部替换", ok,
        "path=%s unrendered=%s" % (path, unrendered[:3]))


def _read_rel_abs(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        return "<MISSING %s: %s>" % (path, e)


def t4_watchdog_mutable():
    try:
        from xlly_harness.server import app as sapp
    except Exception as e:
        rec("server.app 可导入", False, "%s: %s" % (type(e).__name__, e))
        return
    has_api = (hasattr(sapp, "_rearm_parent_watchdog")
               and hasattr(sapp, "_watch_parent_pid"))
    rec("看门狗提供可变目标 API（_rearm_parent_watchdog/_watch_parent_pid）",
        has_api, "")
    if not has_api:
        return
    # 自身 pid 不允许被接管（否则看门狗会盯死自己，语义错误）
    self_norm = sapp._rearm_parent_watchdog(os.getpid())
    rec("接管自身 pid 被规范化为 0", self_norm == 0, "norm=%r" % (self_norm,))
    # 设一个目标后立即读回；立刻复位为 0，避免 5s 后看门狗线程真的退出本进程
    sapp._rearm_parent_watchdog(999999)
    got = sapp._watch_parent_pid()
    sapp._rearm_parent_watchdog(0)
    reset = sapp._watch_parent_pid()
    rec("接管后目标 pid 可读回、关闭后归零",
        got == 999999 and not reset, "got=%r reset=%r" % (got, reset))
    src = _read(os.path.join("xlly_harness", "server", "app.py"))
    ok_diag = ("server.log" in src and "_parent_gone" in src
               and ".flush()" in src and "父进程" in src)
    rec("看门狗死因落盘 logs/server.log（flush + 中文诊断）", ok_diag, "")


def t5_parent_route_contract():
    from xlly_harness.server import routes_status as rs
    has_fns = (hasattr(rs, "parent_watchdog_set")
               and hasattr(rs, "parent_watchdog_get"))
    rec("routes_status 提供看门狗接管读写函数", has_fns, "")
    if not has_fns:
        return
    prev = rs.parent_watchdog_get().get("watching")
    try:
        set1 = rs.parent_watchdog_set({"pid": 4321})
        get1 = rs.parent_watchdog_get()
        set0 = rs.parent_watchdog_set({"pid": 0})
        get0 = rs.parent_watchdog_get()
    finally:
        try:
            rs.parent_watchdog_set({"pid": prev or 0})
        except Exception:
            pass
    ok = (set1.get("ok") is True and set1.get("watching") == 4321
          and get1.get("watching") == 4321
          and set0.get("watching") == 0 and get0.get("watching") == 0)
    rec("契约 POST {pid}->{ok,watching} / pid<=0 关闭 / GET 回读",
        ok, "set1=%s get1=%s set0=%s get0=%s"
        % (set1, get1, set0, get0))
    # HTTP 分发层两个方法都接到同一路由
    app_src = _read(os.path.join("xlly_harness", "server", "app.py"))
    hits = app_src.count('p == "/v1/server/parent"')
    rec("HTTP 分发同时注册 GET 与 POST /v1/server/parent", hits >= 2,
        "命中 %d 处（应 >=2）" % hits)


def t6_client_contract():
    from xlly_harness.client.api import XllyClient
    has = hasattr(XllyClient, "adopt_parent") and hasattr(XllyClient, "parent_watch")
    rec("XllyClient 提供 adopt_parent / parent_watch", has, "")
    sig = inspect.signature(XllyClient._req)
    quiet = sig.parameters.get("quiet")
    rec("_req 有 quiet 参数且默认 False",
        quiet is not None and quiet.default is False,
        "default=%r" % (None if quiet is None else quiet.default,))
    src = inspect.getsource(XllyClient)
    ok_stream = "quiet=True" in src
    rec("stream() 内部走 quiet=True（全屏界面不刷屏）", ok_stream, "")
    if has:
        adopt_src = inspect.getsource(XllyClient.adopt_parent)
        watch_src = inspect.getsource(XllyClient.parent_watch)
        ok2 = ("/v1/server/parent" in adopt_src and "retries=0" in adopt_src
               and "/v1/server/parent" in watch_src and "retries=0" in watch_src)
        rec("adopt_parent/parent_watch 打对路由且 retries=0", ok2, "")


def t7_session_contract():
    from xlly_harness.cli import session as sess
    has = hasattr(sess, "resubscribe") and hasattr(sess, "reconnect")
    rec("session 提供 reconnect/resubscribe 公共函数", has, "")
    if not has:
        return
    try:
        params = list(inspect.signature(sess.resubscribe).parameters)
    except Exception:
        params = []
    rec("resubscribe(client, old_turn_id='', log=None) 签名",
        params[:3] == ["client", "old_turn_id", "log"], str(params))
    rparams = inspect.signature(sess.reconnect).parameters
    rec("reconnect 有 quiet 参数（默认 False）",
        "quiet" in rparams and rparams["quiet"].default is False,
        str(list(rparams)))
    src = inspect.getsource(sess)
    rec("reconnect 成功路径 best-effort 接管看门狗（adopt_parent）",
        "adopt_parent" in src, "")
    rec("resubscribe 返回 {turn_id, how}（active|resumed|空）",
        '"how"' in src and '"turn_id"' in src, "")


def main():
    print("=" * 72)
    print("自重启链路回归（离线）：隔离数据根 %s" % _SANDBOX)
    print("=" * 72)
    try:
        t1_env_for_child()
        t2_launcher_templates()
        t3_launcher_materialized()
        t4_watchdog_mutable()
        t5_parent_route_contract()
        t6_client_contract()
        t7_session_contract()
    finally:
        shutil.rmtree(_SANDBOX, ignore_errors=True)

    ok = sum(1 for _, o, _ in results if o)
    print("\n  小计 %d/%d 通过" % (ok, len(results)))
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
