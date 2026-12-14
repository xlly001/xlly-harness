# -*- coding: utf-8 -*-
"""目标模式**真端到端**回归：Web 端发起 /goal -> 自续引擎 -> 真回合 -> 真工具
-> goal_done -> 证据核查 -> COMPLETED（不花一分钱、不依赖外网）。

为什么要有它（2026-10-18）：
  上一轮把"Web 端与终端同一套 /goal 语义"接通了，但当时的验证只到"事件序列正确"。
  真正按 Web 路径跑一遍才发现一个只有端到端才暴露的 bug：
  `run_selfdrive(resume=True)` 没有把状态从 PAUSED 改回 IN_PROGRESS，
  于是续跑的第 1 轮结束就被"外部停止二次确认"当成被停掉 —— 模型明明写了文件、
  调了 goal_done，最终仍是"自续已跑满 N 轮"的 PAUSED。

做法：把模型换成脚本化的假厂商（`tests/fake_llm_sse.py`），其余全是真货：
  真 HTTP 服务端（子进程）、真 /v1/mode/goal、真自续引擎、真回合、
  真工具执行（write_file 真写盘）、真 goal_done、真证据核查。

场景：
  A. 直达成：模型首轮就 write_file + goal_done -> COMPLETED，文件内容正确
  B. 跑满再续：第 1 轮只回正文 -> PAUSED；Web `/v1/mode/resume` -> 第 2 轮达成
     （这条正好钉住上面那个 resume bug）

运行：python tests/goal_web_e2e_test.py
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

PY = sys.executable
SERVER_LOG = os.path.join(tempfile.gettempdir(), "xlly_e2e_server.log")
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def job_view(resp):
    """`/v1/mode/job` 的返回结构是 {job:{status,result,...}, events, offset}。

    `status`/`result` 在**嵌套的 job 里**，不在顶层 —— 读顶层会一直拿到空字符串
    （第一次写这个 E2E 时的"三连失败、但盘上状态其实已 COMPLETED"就是这个原因）。
    """
    d = (resp or {}).get("job")
    return d if isinstance(d, dict) else (resp or {})


def free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def http(method, url, payload=None, timeout=30):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def wait_health(base, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            http("GET", base + "/health", timeout=3)
            return True
        except Exception:                                        # noqa: BLE001
            time.sleep(0.4)
    return False


def write_cfg(data_dir, fake_port, max_rounds):
    """写一份**无 BOM** 的最小配置（带 BOM 会整份被忽略，2026-10-18 修过）。"""
    cfg = (
        "[openai]\n"
        "base_url = \"http://127.0.0.1:%d/v1\"\n"
        "model = \"fake-model\"\n"
        "\n"
        "[agent]\n"
        "goal_selfdrive = true\n"
        "goal_selfdrive_max_rounds = %d\n"
        "\n"
        "[permission]\n"
        "level = \"full\"\n" % (fake_port, max_rounds))
    with open(os.path.join(data_dir, "config.toml"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(cfg)
    with open(os.path.join(data_dir, "secrets.toml"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write('api_key = "fake-key"\n')


def run_scenario(tag, mode, max_rounds, with_resume, expect_reject=False,
                 stop_after=0.0, resume_fix=False):
    """起一套假厂商 + 沙箱服务端，跑一个场景；返回 (ok, notes)。"""
    print()
    print("场景 %s：mode=%s max_rounds=%d resume=%s"
          % (tag, mode, max_rounds, with_resume))
    print("-" * 62)
    base_dir = tempfile.mkdtemp(prefix="xlly_e2e_%s_" % tag)
    out_dir = os.path.join(base_dir, "out")
    os.makedirs(out_dir, exist_ok=True)
    answer = os.path.join(out_dir, "answer.txt")
    fake_port = free_port()
    srv_port = free_port()
    write_cfg(base_dir, fake_port, max_rounds)

    env = dict(os.environ)
    env.update({"XLLY_DATA": base_dir, "XLLY_PORT": str(srv_port),
                "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    fake = srv = None
    try:
        fake = subprocess.Popen(
            [PY, "-X", "utf8", os.path.join(HERE, "fake_llm_sse.py"),
             "--port", str(fake_port), "--answer", answer,
             "--mode", mode, "--log", os.path.join(base_dir, "fake.log")],
            cwd=HERE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # 等假厂商起来
        t0 = time.time()
        while time.time() - t0 < 30:
            try:
                socket.create_connection(("127.0.0.1", fake_port), 1).close()
                break
            except OSError:
                time.sleep(0.2)

        logf = open(SERVER_LOG, "a", encoding="utf-8", errors="replace")
        srv = subprocess.Popen([PY, "-X", "utf8", "-m", "xlly_harness.server.app"],
                               cwd=ROOT, env=env, stdout=logf, stderr=logf)
        base = "http://127.0.0.1:%d" % srv_port
        if not wait_health(base):
            check("[%s] 服务端起来了" % tag, False, "见 %s" % SERVER_LOG)
            return False
        check("[%s] 服务端起来了" % tag, True)

        st = http("GET", base + "/v1/mode/status")
        sd = ((st.get("goal") or {}).get("selfdrive") or {})
        check("[%s] 自续开关生效" % tag, sd.get("enabled") is True, sd)
        check("[%s] 轮数上限生效" % tag, sd.get("max_rounds") == max_rounds, sd)

        def run_job(path, payload):
            r = http("POST", base + "/v1/mode/" + path, payload)
            jid = str(r.get("jid") or "")
            if not jid:
                return None, {"error": "no jid", "resp": r}
            t0 = time.time()
            while time.time() - t0 < 180:
                time.sleep(1.0)
                resp = http("GET", base + "/v1/mode/job?jid=%s&offset=0" % jid)
                cur = job_view(resp)
                if str(cur.get("status") or "") not in ("", "running"):
                    return cur, resp
            return None, {"error": "timeout"}

        goal_text = "把 42 写进 %s 然后宣告达成" % answer
        stop_elapsed = 0.0
        if stop_after:
            # 场景 D：回合还在跑的时候从接口端请求停止 —— 必须很快收敛到暂停，
            # 而不是等那轮慢调用自己跑完。
            r = http("POST", base + "/v1/mode/goal", {"text": goal_text})
            jid = str(r.get("jid") or "")
            time.sleep(stop_after)
            http("POST", base + "/v1/mode/stop", {"jid": jid})
            t_stop = time.time()
            job, job_resp = None, {}
            while time.time() - t_stop < 60:
                time.sleep(0.5)
                resp = http("GET", base + "/v1/mode/job?jid=%s&offset=0" % jid)
                cur = job_view(resp)
                if str(cur.get("status") or "") not in ("", "running"):
                    job, job_resp = cur, resp
                    break
            stop_elapsed = time.time() - t_stop
        else:
            job, job_resp = run_job("goal", {"text": goal_text})
        status = str((job or {}).get("status") or "")
        result = (job or {}).get("result") or {}
        state = str(result.get("state") or "")
        events = [str((e or {}).get("text") or "") for e in
                  ((job_resp or {}).get("events") or [])]
        if resume_fix:
            # 完整闭环：证据驳回至上限 -> 人把缺失文件补上 -> resume -> 达成。
            # 这条同时验证 ①连续驳回上限 ②resume 复位 streak ③证据核查在续跑时
            # 真的会重新核对盘上文件（补上就能过）。
            check("[%s] 第 1 次因连续驳回而 paused" % tag, status == "paused", status)
            check("[%s] 第 1 次轮次=3（达到驳回上限）" % tag,
                  int(result.get("rounds") or 0) == 3, result.get("rounds"))
            claimed = answer + ".NOT_THERE"
            check("[%s] 被驳回、文件确实不存在" % tag, not os.path.isfile(claimed),
                  claimed)
            # 人工把缺失证据补上
            with open(claimed, "w", encoding="utf-8", newline="\n") as f:
                f.write("42\n")
            check("[%s] 人工补证据完成" % tag, os.path.isfile(claimed))
            job2, _ = run_job("resume", {"text": ""})
            status2 = str((job2 or {}).get("status") or "")
            result2 = (job2 or {}).get("result") or {}
            check("[%s] resume 后 -> done" % tag, status2 == "done", status2)
            check("[%s] resume 后 state=COMPLETED" % tag,
                  str(result2.get("state") or "") == "GOAL_COMPLETED",
                  result2.get("state"))
            gs_path0 = os.path.join(base_dir, "goal_state.json")
            if os.path.isfile(gs_path0):
                with open(gs_path0, encoding="utf-8") as f:
                    g0 = json.load(f)
                sd0 = g0.get("selfdrive") or {}
                check("[%s] 达成后 streak 归零" % tag,
                      int(sd0.get("claim_reject_streak") or 0) == 0,
                      sd0.get("claim_reject_streak"))
                check("[%s] 达成后 armed=False" % tag, sd0.get("armed") is False,
                      sd0.get("armed"))
            return not FAILS
        if stop_after:
            check("[%s] 停止后终态 = paused" % tag, status == "paused", status)
            check("[%s] 停止在 %.1fs 内生效（不等慢调用跑完）" % (tag, stop_elapsed),
                  stop_elapsed < 25.0, stop_elapsed)
            check("[%s] 事件/原因里说明是「停止」" % tag,
                  any("停止" in t for t in events) or "停止" in str(result.get("reason")),
                  events[-3:])
        elif expect_reject:
            # 声称的产出物不在盘上 -> 声明必须被驳回，绝不能 COMPLETED
            check("[%s] 终态不是 done（不能谎报达成）" % tag, status != "done", status)
            check("[%s] state 不是 COMPLETED" % tag, state != "GOAL_COMPLETED", state)
            check("[%s] 事件里有「完成声明被驳回」" % tag,
                  any("驳回" in t for t in events),
                  [t for t in events if "驳回" in t][:1])
            # 同一批缺口连续 3 次就停，不耗满 max_rounds（这里给 6 轮）
            _rounds = int(result.get("rounds") or 0)
            check("[%s] 连续驳回 3 次后主动停（轮次=3，不是 6）" % tag,
                  _rounds == 3, _rounds)
            check("[%s] 原因说明「停止重试」" % tag,
                  "停止重试" in str(result.get("reason"))
                  or "连续" in str(result.get("reason")),
                  result.get("reason"))
        elif with_resume:
            check("[%s] 第 1 次跑满轮数 -> paused" % tag, status == "paused", status)
            check("[%s] answer.txt 还没写" % tag, not os.path.isfile(answer),
                  os.path.isfile(answer))
            job2, _ = run_job("resume", {"text": ""})
            status2 = str((job2 or {}).get("status") or "")
            result2 = (job2 or {}).get("result") or {}
            check("[%s] resume 后 -> done" % tag, status2 == "done", status2)
            check("[%s] resume 后 state=COMPLETED" % tag,
                  str(result2.get("state") or "") == "GOAL_COMPLETED",
                  result2.get("state"))
            check("[%s] resume 后轮次=2" % tag, int(result2.get("rounds") or 0) == 2,
                  result2.get("rounds"))
        else:
            check("[%s] job 终态 done" % tag, status == "done", status)
            check("[%s] state=GOAL_COMPLETED" % tag, state == "GOAL_COMPLETED", state)
            check("[%s] 轮次=1" % tag, int(result.get("rounds") or 0) == 1,
                  result.get("rounds"))

        ok_file = os.path.isfile(answer)
        if not stop_after:
            check("[%s] answer.txt 被真工具写出来了" % tag, ok_file, answer)
            if ok_file:
                with open(answer, encoding="utf-8") as f:
                    check("[%s] 内容就是 42" % tag, f.read().strip() == "42")

        # 证据核查确实生效：outputs 里声称的文件在盘上 -> 才可能 COMPLETED
        gs_path = os.path.join(base_dir, "goal_state.json")
        if os.path.isfile(gs_path):
            with open(gs_path, encoding="utf-8") as f:
                gstate = json.load(f)
            jobsd = gstate.get("selfdrive") or {}
            if stop_after:
                # 停止场景：进度保住、状态是 PAUSED、armed 仍真（还能 resume），
                # 而且**不能**有达成记录。
                check("[%s] 落盘状态 = PAUSED" % tag,
                      str(gstate.get("state")) == "GOAL_PAUSED", gstate.get("state"))
                check("[%s] armed 仍为真（可 resume）" % tag,
                      bool(jobsd.get("armed")) is True, jobsd.get("armed"))
                check("[%s] 未被误记成达成" % tag,
                      not jobsd.get("done_claimed"), jobsd.get("done_claimed"))
            elif expect_reject:
                check("[%s] 盘上状态不是 COMPLETED" % tag,
                      str(gstate.get("state")) != "GOAL_COMPLETED",
                      gstate.get("state"))
                check("[%s] verify_gap 记录了缺口" % tag,
                      bool(str(jobsd.get("verify_gap") or "").strip()),
                      jobsd.get("verify_gap"))
                check("[%s] armed 仍为真（还没达成，可 resume）" % tag,
                      bool(jobsd.get("armed")) is True, jobsd.get("armed"))
            else:
                check("[%s] 落盘状态是 COMPLETED" % tag,
                      str(gstate.get("state")) == "GOAL_COMPLETED", gstate.get("state"))
                check("[%s] done_outputs 记录了产出物" % tag,
                      bool(jobsd.get("done_outputs")), jobsd.get("done_outputs"))
        return not FAILS
    finally:
        for p in (srv, fake):
            try:
                if p is not None:
                    p.terminate()
                    p.wait(timeout=10)
            except Exception:                                    # noqa: BLE001
                try:
                    p.kill()
                except Exception:                                # noqa: BLE001
                    pass
        # 不让临时沙箱越积越多（失败时保留，便于事后看现场）
        if not FAILS:
            try:
                import shutil as _sh
                _sh.rmtree(base_dir, ignore_errors=True)
            except Exception:                                    # noqa: BLE001
                pass


def run_kill_resume_scenario(tag="F"):
    """崩溃恢复：回合跑到一半**硬杀服务端** -> 重启 -> resume 必须能接着跑到达成。

    这是唯一没有端到端覆盖的可靠性路径，涉及三件事一起工作：
      · goal_state 在硬杀后仍是 armed（进度没丢）
      · engine_lock 的陈旧锁能被新进程接管（按 pid 存活判断）
      · 重启后 `boot.resume.check_and_resume()` 可能自动接续被中断的回合，
        也可能等我们显式 `/v1/mode/resume` —— 两种都要能收尾。
    """
    print()
    print("场景 %s：回合中硬杀服务端 -> 重启 -> resume 到达成" % tag)
    print("-" * 62)
    base_dir = tempfile.mkdtemp(prefix="xlly_e2e_%s_" % tag)
    out_dir = os.path.join(base_dir, "out")
    os.makedirs(out_dir, exist_ok=True)
    answer = os.path.join(out_dir, "answer.txt")
    fake_port = free_port()
    port1 = free_port()
    write_cfg(base_dir, fake_port, 3)
    env = dict(os.environ)
    env.update({"XLLY_DATA": base_dir, "XLLY_PORT": str(port1),
                "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    fake = srv = srv2 = None
    try:
        fake = subprocess.Popen(
            [PY, "-X", "utf8", os.path.join(HERE, "fake_llm_sse.py"),
             "--port", str(fake_port), "--answer", answer,
             "--mode", "slow", "--log", os.path.join(base_dir, "fake.log")],
            cwd=HERE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < 30:
            try:
                socket.create_connection(("127.0.0.1", fake_port), 1).close()
                break
            except OSError:
                time.sleep(0.2)

        logf = open(SERVER_LOG, "a", encoding="utf-8", errors="replace")
        srv = subprocess.Popen([PY, "-X", "utf8", "-m", "xlly_harness.server.app"],
                               cwd=ROOT, env=env, stdout=logf, stderr=logf)
        base1 = "http://127.0.0.1:%d" % port1
        if not wait_health(base1):
            check("[%s] 第一次服务端起来了" % tag, False)
            return False
        check("[%s] 第一次服务端起来了" % tag, True)
        http("POST", base1 + "/v1/mode/goal",
             {"text": "把 42 写进 %s" % answer})
        time.sleep(2.5)      # 让回合真的进到"模型调用中"（slow 模式睡 8 秒）
        # 硬杀（不是 stop：模拟崩溃/断电）
        srv.kill()
        try:
            srv.wait(timeout=15)
        except Exception:                                        # noqa: BLE001
            pass
        check("[%s] 服务端已被硬杀" % tag, srv.poll() is not None)

        gs_path = os.path.join(base_dir, "goal_state.json")
        armed = None
        if os.path.isfile(gs_path):
            with open(gs_path, encoding="utf-8") as f:
                g0 = json.load(f)
            armed = ((g0.get("selfdrive") or {}).get("armed"))
            check("[%s] 硬杀后盘上仍 armed（进度没丢）" % tag, armed is True, armed)
            check("[%s] 硬杀后没被误判成达成" % tag,
                  str(g0.get("state")) != "GOAL_COMPLETED", g0.get("state"))

        # 重启（新端口，避免旧 socket 残留干扰；数据根相同）
        port2 = free_port()
        env2 = dict(env)
        env2["XLLY_PORT"] = str(port2)
        logf2 = open(SERVER_LOG, "a", encoding="utf-8", errors="replace")
        srv2 = subprocess.Popen([PY, "-X", "utf8", "-m", "xlly_harness.server.app"],
                                cwd=ROOT, env=env2, stdout=logf2, stderr=logf2)
        base2 = "http://127.0.0.1:%d" % port2
        if not wait_health(base2):
            check("[%s] 重启后服务端起来了" % tag, False, SERVER_LOG)
            return False
        check("[%s] 重启后服务端起来了" % tag, True)

        # 先给 boot 自动接续一点时间；没完成就显式 resume
        def _state_now():
            try:
                st = http("GET", base2 + "/v1/mode/status")
                return str(((st.get("goal") or {}).get("state")) or "")
            except Exception:                                    # noqa: BLE001
                return ""

        done = False
        t1 = time.time()
        # boot 的回合级接续 2 秒内就会有动作；给 8 秒足够，不必干等 25 秒
        while time.time() - t1 < 8:
            if _state_now() == "GOAL_COMPLETED":
                done = True
                break
            time.sleep(1.0)
        # 只是记录：boot 可能自动接续并跑完，也可能等显式 resume —— 两种都合法
        print("  [..] boot 自动接续跑完了 = %s（不是失败条件）" % done)

        if not done:
            # 诊断：resume 前把锁的现场打出来（这是排查"崩溃后 resume 被锁挡住"的关键）
            _lock = os.path.join(base_dir, "engine.lock")
            if os.path.isfile(_lock):
                with open(_lock, encoding="utf-8") as f:
                    print("  [..] resume 前的锁: %s" % f.read().strip()[:300])
            else:
                print("  [..] resume 前没有锁文件")
            r = http("POST", base2 + "/v1/mode/resume", {"text": ""})
            check("[%s] 没有被陈旧 engine_lock 挡住" % tag,
                  not r.get("engine_busy"), r)
            jid = str(r.get("jid") or "")
            t2 = time.time()
            while jid and time.time() - t2 < 120:
                time.sleep(1.0)
                cur = job_view(http("GET",
                                    base2 + "/v1/mode/job?jid=%s&offset=0" % jid))
                if str(cur.get("status") or "") not in ("", "running"):
                    break
            t3 = time.time()
            while time.time() - t3 < 20:
                if _state_now() == "GOAL_COMPLETED":
                    break
                time.sleep(0.5)

        if os.path.isfile(gs_path):
            with open(gs_path, encoding="utf-8") as f:
                g1 = json.load(f)
            check("[%s] 最终状态 = GOAL_COMPLETED" % tag,
                  str(g1.get("state")) == "GOAL_COMPLETED", g1.get("state"))
            check("[%s] 达成后 armed=False" % tag,
                  (g1.get("selfdrive") or {}).get("armed") is False,
                  (g1.get("selfdrive") or {}).get("armed"))
        check("[%s] 产物文件被真工具写出" % tag, os.path.isfile(answer), answer)
        if os.path.isfile(answer):
            with open(answer, encoding="utf-8") as f:
                check("[%s] 内容就是 42" % tag, f.read().strip() == "42")
        return not FAILS
    finally:
        for p in (srv2, srv, fake):
            try:
                if p is not None and p.poll() is None:
                    p.terminate()
                    p.wait(timeout=10)
            except Exception:                                    # noqa: BLE001
                try:
                    p.kill()
                except Exception:                                # noqa: BLE001
                    pass
        os.environ.pop("PYTHON_DATA", None)
        if not FAILS:
            try:
                import shutil as _sh
                _sh.rmtree(base_dir, ignore_errors=True)
            except Exception:                                    # noqa: BLE001
                pass


def main():
    print("=" * 62)
    print("目标模式真端到端（假厂商 + 真服务端 + 真引擎 + 真工具 + 真证据核查）")
    print("=" * 62)
    try:
        os.unlink(SERVER_LOG)
    except OSError:
        pass
    run_scenario("A", "done-first", 1, with_resume=False)
    if FAILS:
        print("\n场景 A 已失败，跳过后续场景")
    else:
        run_scenario("B", "content-then-tools", 1, with_resume=True)
    if not FAILS:
        # 场景 C：证据核查必须真的拦人 —— 声称的产出物不在盘上，绝不 COMPLETED；
        # 而且同一缺口连续 3 次后就该停（给 6 轮，验证它不耗满）
        run_scenario("C", "bad-evidence", 6, with_resume=False, expect_reject=True)
    if not FAILS:
        # 场景 D：回合进行中从接口端停止 —— 要快速收敛到暂停
        run_scenario("D", "slow", 3, with_resume=False, stop_after=2.5)
    if not FAILS:
        # 场景 E：完整闭环 —— 连续驳回上限 -> 人补证据 -> resume -> 达成
        run_scenario("E", "bad-evidence", 6, with_resume=False, resume_fix=True)
    if not FAILS:
        # 场景 F：崩溃恢复 —— 回合中硬杀服务端 -> 重启 -> resume 到达成
        run_kill_resume_scenario("F")
    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("目标模式真端到端测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
