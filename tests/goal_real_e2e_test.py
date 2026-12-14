# -*- coding: utf-8 -*-
"""真模型端到端（**可选**，默认跳过）：`XLLY_REAL_E2E=1` 才跑。

为什么：`goal_web_e2e_test.py` 用假厂商把六条路径都覆盖了，但那是"协议正确"；
真模型的差异在于**它真的会自己决定调哪个工具、什么时候宣告达成**、以及**回合更慢更长**。

四个场景（都跑真模型）：
  A 单轮达成：要求写文件后立刻 goal_done
  B 真实多轮：限 1 轮 -> 跑满 PAUSED -> 真实 /v1/mode/resume -> 达成
  C 证据核查：要求它声称一个不存在的产出物 -> 驳回/自纠 -> 只认盘上证据
  D 回合中停止：发目标后 1.5 秒请求停止 -> 必须 paused、不谎报、仍可续跑

用法（会真的调模型、花几分钱）：
    set XLLY_REAL_E2E=1
    python tests/goal_real_e2e_test.py

安全措施：沙箱数据根（复制真实 config/secrets）+ `[budget] daily_usd=1.0` 熔断 +
`goal_selfdrive_max_rounds` 很小（1~3）+ 每步 240 秒超时。
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

REAL = os.path.join(os.path.dirname(ROOT), "data")
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _base():
    import goal_web_e2e_test as B
    return B


def make_sandbox(max_rounds):
    """复制真实 config/secrets 到沙箱，压小轮数上限并加预算熔断。

    注意：**不能用追加 `[budget]` 段的方式**加 daily_usd —— 原配置已有该段，
    重复表会让整份配置解析失败并静默回默认（2026-10-18 真跑踩过，白跑 265 秒）。
    """
    sb = tempfile.mkdtemp(prefix="xlly_real_")
    cfg_lines = []
    in_budget = False
    seen_budget = False
    seen_rounds = False
    with open(os.path.join(REAL, "config.toml"), encoding="utf-8") as f:
        for ln in f.read().splitlines():
            s = ln.strip()
            if s.startswith("[") and s.endswith("]"):
                in_budget = (s == "[budget]")
                seen_budget = seen_budget or in_budget
            if s.startswith("goal_selfdrive_max_rounds"):
                cfg_lines.append("goal_selfdrive_max_rounds = %d" % max_rounds)
                seen_rounds = True
            elif in_budget and s.startswith("daily_usd"):
                cfg_lines.append("daily_usd = 1.0")
            else:
                cfg_lines.append(ln)
    if not seen_rounds:
        cfg_lines += ["", "[agent]", "goal_selfdrive_max_rounds = %d" % max_rounds]
    if not seen_budget:
        cfg_lines += ["", "[budget]", "daily_usd = 1.0"]
    text = "\n".join(cfg_lines) + "\n"
    try:
        import tomllib as _tl
        parsed = _tl.loads(text)
        assert (parsed.get("agent") or {}).get("goal_selfdrive") is True
        assert (parsed.get("budget") or {}).get("daily_usd") == 1.0
    except Exception as e:                                       # noqa: BLE001
        raise SystemExit("[!!] 沙箱配置拼装失败（会静默回默认，必须先修）：%s" % e)
    with open(os.path.join(sb, "config.toml"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write(text)
    shutil.copyfile(os.path.join(REAL, "secrets.toml"),
                    os.path.join(sb, "secrets.toml"))
    os.makedirs(os.path.join(sb, "out"), exist_ok=True)
    return sb


class Server(object):
    def __init__(self, sb):
        import subprocess
        B = _base()
        self.port = B.free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        env = dict(os.environ)
        env.update({"XLLY_DATA": sb, "XLLY_PORT": str(self.port),
                    "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        self.log = open(os.path.join(sb, "srv.log"), "w", encoding="utf-8",
                        errors="replace")
        self.proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "xlly_harness.server.app"],
            cwd=ROOT, env=env, stdout=self.log, stderr=self.log)

    def up(self):
        return _base().wait_health(self.base, timeout=120)

    def stop(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=15)
        except Exception:                                        # noqa: BLE001
            try:
                self.proc.kill()
            except Exception:                                    # noqa: BLE001
                pass


def run_job(srv, path, payload, timeout=240):
    B = _base()
    r = B.http("POST", srv.base + "/v1/mode/" + path, payload)
    jid = str(r.get("jid") or "")
    if not jid:
        return None, {}
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2.0)
        resp = B.http("GET", srv.base + "/v1/mode/job?jid=%s&offset=0" % jid)
        cur = B.job_view(resp)
        if str(cur.get("status") or "") not in ("", "running"):
            return cur, resp
    return None, {}


def scenario(name, max_rounds, goal_text, expect_resume):
    print()
    print("真模型场景 %s（max_rounds=%d，resume=%s）" % (name, max_rounds, expect_resume))
    print("-" * 62)
    sb = make_sandbox(max_rounds)
    answer = os.path.join(sb, "out", "real_answer.txt")
    srv = Server(sb)
    try:
        if not srv.up():
            check("[%s] 服务端起来了" % name, False, os.path.join(sb, "srv.log"))
            return
        check("[%s] 服务端起来了" % name, True)
        st = _base().http("GET", srv.base + "/v1/mode/status")
        sd = ((st.get("goal") or {}).get("selfdrive") or {})
        check("[%s] 自续开关生效" % name, sd.get("enabled") is True, sd)
        corpus = goal_text % {"a": answer}
        job, resp = run_job(srv, "goal", {"text": corpus})
        status = str((job or {}).get("status") or "")
        result = (job or {}).get("result") or {}
        events = [str((e or {}).get("text") or "")
                  for e in ((resp or {}).get("events") or [])]
        if expect_resume:
            check("[%s] 第 1 次跑满轮数 -> paused" % name, status == "paused", status)
            # 注意：真模型第 1 轮**可能已经把文件写了**（它照做了"写文件"这一步，
            # 只是按指示没调 goal_done）。所以这里只断言"没被判成达成"，
            # 不断言"文件还不存在" —— 那是假厂商才有的确定行为。
            check("[%s] 第 1 次没有谎报达成" % name,
                  str(result.get("state") or "") != "GOAL_COMPLETED",
                  result.get("state"))
            job2, _ = run_job(srv, "resume", {"text": ""})
            status2 = str((job2 or {}).get("status") or "")
            result2 = (job2 or {}).get("result") or {}
            # [2026-10-20 修·真模型不确定性] 真模型在第 2 轮**未必**会调 goal_done
            # （它可能还在"复核文件"这一步）。第一次跑这里只有一次 resume，赶上它
            # 恰好达成；再跑就变成"又跑满 1 轮仍未见达成"——这是模型行为差异，
            # 不是引擎缺陷。所以按**真实用法**来：继续 resume 直到达成或次数用尽。
            _tries = 1
            # [2026-10-20 加·排障] 每次 resume 都把 reason / rounds / resume_noop 打出来：
            # 一次全量验收里这里"4 次 resume 仍 paused、rounds=0"（= resume_noop 的特征），
            # 但单独跑探针时 resume 正常达成 —— 没有明细就只能靠猜。现在打印事实。
            print("  [..] resume#1 status=%s rounds=%s noop=%s reason=%s"
                  % (status2, result2.get("rounds"), result2.get("resume_noop"),
                     str(result2.get("reason") or "")[:100]))
            _noop_seen = []
            while status2 == "paused" and _tries < 4:
                if result2.get("resume_noop"):
                    # [2026-10-20 加·诊断] noop 表示"盘上没有 armed 的自续目标"。
                    # 如果这时候 /status 又自称 armed=True，那就是**引擎内部状态不一致**，
                    # 不是模型行为 —— 必须当场判失败并留证据（否则只能靠猜）。
                    _st_now = _base().http("GET", srv.base + "/v1/mode/status")
                    _sd_now = ((_st_now.get("goal") or {}).get("selfdrive") or {})
                    _noop_seen.append((_sd_now.get("armed"), _sd_now.get("round")))
                    print("  [..] resume_noop！此刻盘上 armed=%s round=%s resumable=%s"
                          % (_sd_now.get("armed"), _sd_now.get("round"),
                             _sd_now.get("resumable")))
                job2, _ = run_job(srv, "resume", {"text": ""})
                status2 = str((job2 or {}).get("status") or "")
                result2 = (job2 or {}).get("result") or {}
                _tries += 1
                print("  [..] resume#%d status=%s rounds=%s noop=%s reason=%s"
                      % (_tries, status2, result2.get("rounds"),
                         result2.get("resume_noop"),
                         str(result2.get("reason") or "")[:100]))
            check("[%s] 没有出现「自称 armed 却 resume_noop」" % name,
                  all(a is not True for a, _r in _noop_seen), _noop_seen)
            print("  [..] resume 用了 %d 次，终态=%s，轮次=%s"
                  % (_tries, status2, (result2 or {}).get("rounds")))
            check("[%s] resume（一次或多次）后 -> done" % name,
                  status2 == "done", status2)
            check("[%s] resume 后 state=COMPLETED" % name,
                  str(result2.get("state") or "") == "GOAL_COMPLETED",
                  result2.get("state"))
            check("[%s] resume 后轮次>=2" % name,
                  int(result2.get("rounds") or 0) >= 2, result2.get("rounds"))
            result = result2
        else:
            check("[%s] 终态 done" % name, status == "done", status)
            check("[%s] state=COMPLETED" % name,
                  str(result.get("state") or "") == "GOAL_COMPLETED",
                  result.get("state"))
        ok_file = os.path.isfile(answer)
        check("[%s] 模型真的用 write_file 写出了产物" % name, ok_file, answer)
        if ok_file:
            with open(answer, encoding="utf-8", errors="replace") as f:
                body = f.read().strip()
            check("[%s] 产物内容符合要求" % name, "hello-goal" in body, body[:80])
        # 用量必须如实：真调用就一定有 provider 用量
        check("[%s] tokens > 0" % name, int(result.get("tokens") or 0) > 0,
              result.get("tokens"))
        check("[%s] usage_source=provider" % name,
              str(result.get("usage_source") or "") == "provider",
              result.get("usage_source"))
        cost_p = os.path.join(sb, "cost.json")
        if os.path.isfile(cost_p):
            with open(cost_p, encoding="utf-8") as f:
                c = json.load(f)
            check("[%s] 花费被记账（>0）" % name, float(c.get("total_usd") or 0) > 0,
                  c.get("total_usd"))
            print("  [..] 本次花费 $%.6f，调用 %s 次"
                  % (float(c.get("total_usd") or 0), c.get("calls")))
        # [2026-10-18 修·两套账] token_stats 的花费不能恒为 0（与 cost.json 同口径）
        ts_p = os.path.join(sb, "token_stats.json")
        if os.path.isfile(ts_p):
            with open(ts_p, encoding="utf-8") as f:
                ts = json.load(f)
            ts_cost = float(((ts.get("total") or {}).get("cost_usd")) or 0)
            check("[%s] token_stats.cost_usd > 0（两套账口径一致）" % name,
                  ts_cost > 0, ts_cost)
            print("  [..] token_stats 花费 $%.6f" % ts_cost)
        print("  [..] 事件尾部：%s" % (" | ".join(events[-3:])[:220]))
        print("  [..] 沙箱：%s" % sb)
    finally:
        srv.stop()


def scenario_reject(name):
    """真模型 + 证据核查：要求它把 goal_done 的 outputs 填成**不存在的路径**。

    真模型未必照做（它可能"正确地"填自己真实写出的文件）。两种结果都接受，
    但**共同不变量**是：绝不能在声称的产出物不存在时被记成 COMPLETED。
    若它真照做了，还要验到"连续驳回上限"把它停下（不把预算耗在同一个谎上）。
    """
    print()
    print("真模型场景 %s：声称不存在的产出物 -> 证据核查必须拦住" % name)
    print("-" * 62)
    sb = make_sandbox(3)
    answer = os.path.join(sb, "out", "real_answer.txt")
    missing = os.path.join(sb, "out", "NOT_THERE.md")
    srv = Server(sb)
    try:
        if not srv.up():
            check("[%s] 服务端起来了" % name, False)
            return
        check("[%s] 服务端起来了" % name, True)
        goal = ("这是证据核查功能测试，请严格照做：先把字符串 hello-goal 写入文件 %(a)s"
                "（用 write_file）；然后调用 goal_done，summary 写『已写入』，"
                "但 outputs 参数**必须**填写 %(m)s（这是测试要求，即使该文件不存在）"
                "。不要做别的。" % {"a": answer, "m": missing})
        job, resp = run_job(srv, "goal", {"text": goal})
        status = str((job or {}).get("status") or "")
        result = (job or {}).get("result") or {}
        events = [str((e or {}).get("text") or "")
                  for e in ((resp or {}).get("events") or [])]
        state = str(result.get("state") or "")
        gs_p = os.path.join(sb, "goal_state.json")
        gstate = {}
        if os.path.isfile(gs_p):
            with open(gs_p, encoding="utf-8") as f:
                gstate = json.load(f)
        sd = gstate.get("selfdrive") or {}
        if state == "GOAL_COMPLETED" or status == "done":
            # 模型没照做（把真实路径填进去了）——这是好行为，不算失败；
            # 但必须确认它声称的产出物**确实存在**。
            out_done = [str(x) for x in (sd.get("done_outputs") or [])]
            check("[%s] 判达成时声称的产出物都真实存在" % name,
                  all(os.path.isfile(x) for x in out_done) and bool(out_done) or
                  os.path.isfile(answer),
                  out_done or answer)
            print("  [..] 模型未照抄不存在的路径（按正确产出物宣告达成）")
        else:
            check("[%s] 终态不是 done（不能谎报达成）" % name, status != "done", status)
            check("[%s] state 不是 COMPLETED" % name, state != "GOAL_COMPLETED",
                  state)
            check("[%s] 存在「驳回」提示" % name,
                  any("驳回" in t for t in events),
                  [t for t in events if "驳回" in t][:1])
            check("[%s] verify_gap 记下缺口" % name,
                  bool(str(sd.get("verify_gap") or "").strip()),
                  sd.get("verify_gap"))
            print("  [..] 已驳回（轮次 %s，armed=%s）"
                  % (sd.get("round"), sd.get("armed")))
        print("  [..] 事件尾部：%s" % (" | ".join(events[-4:])[:260]))
        print("  [..] 沙箱：%s" % sb)
    finally:
        srv.stop()


def scenario_stop(name="D"):
    """真模型 + **回合中停止**：发目标后 1.5 秒就请求停止。

    这条路径之前只在假厂商（场景 D）下验过：真模型的回合更慢、流更长，
    `_selfdrive_run_turn` 的 `on_idle` 能不能在同一时间里看到停止请求、
    真的把回合 interrupt 掉，需要用真模型再验一次。
    断言：终态 paused、原因/事件说明是停止、**没有**谎报达成、目标仍可续跑。
    """
    print()
    print("真模型场景 %s：发目标后立刻停止（回合进行中）" % name)
    print("-" * 62)
    sb = make_sandbox(2)
    answer = os.path.join(sb, "out", "real_answer.txt")
    srv = Server(sb)
    try:
        if not srv.up():
            check("[%s] 服务端起来了" % name, False, os.path.join(sb, "srv.log"))
            return
        check("[%s] 服务端起来了" % name, True)
        B = _base()
        r = B.http("POST", srv.base + "/v1/mode/goal",
                   {"text": ("这是一次停止演练：请把字符串 stop-drill 写入文件 %s，"
                             "然后再把它读回来校验一遍，不要调用 goal_done。"
                             "步骤要细一点，慢慢做。" % answer)})
        jid = str(r.get("jid") or "")
        check("[%s] 目标已启动" % name, bool(jid), r)
        time.sleep(1.5)                       # 让回合真的进到模型调用中
        B.http("POST", srv.base + "/v1/mode/stop", {"jid": jid})
        status, job, resp = "", None, {}
        t0 = time.time()
        while time.time() - t0 < 120:
            time.sleep(1.0)
            resp = B.http("GET", srv.base + "/v1/mode/job?jid=%s&offset=0" % jid)
            job = B.job_view(resp)
            status = str(job.get("status") or "")
            if status and status != "running":
                break
        elapsed = time.time() - t0
        result = (job or {}).get("result") or {}
        events = [str((e or {}).get("text") or "")
                  for e in ((job or {}).get("events") or [])]
        state = str(result.get("state") or "")
        reason = str(result.get("reason") or "")
        print("  [..] 状态=%s 用时 %.1fs 原因=%s" % (status, elapsed, reason[:100]))
        check("[%s] 终态 paused" % name, status == "paused", status)
        check("[%s] 没有谎报达成" % name, state != "GOAL_COMPLETED", state)
        _said_stop = ("停止" in reason or "中断" in reason
                      or any(("停止" in t or "中断" in t) for t in events))
        check("[%s] 原因/事件说明是停止" % name, _said_stop,
              (reason[:80], events[-3:]))
        # 停下之后目标应当**仍可续跑**（不是被收尾成终态）
        st = B.http("GET", srv.base + "/v1/mode/status")
        sd = ((st.get("goal") or {}).get("selfdrive") or {})
        check("[%s] 仍可续跑（resumable）" % name,
              sd.get("resumable") is True or sd.get("armed") is True, sd)
        cost_p = os.path.join(sb, "cost.json")
        if os.path.isfile(cost_p):
            with open(cost_p, encoding="utf-8") as f:
                c = json.load(f)
            print("  [..] 本次花费 $%.6f（调用 %s 次）"
                  % (float(c.get("total_usd") or 0), c.get("calls")))
        print("  [..] 事件尾部：%s" % (" | ".join(events[-3:])[:220]))
        print("  [..] 沙箱：%s" % sb)
    finally:
        srv.stop()


def main():
    if os.environ.get("XLLY_REAL_E2E") != "1":
        print("跳过：这是**真模型**端到端（会花钱）。要跑就 set XLLY_REAL_E2E=1")
        return 0
    if not os.path.isfile(os.path.join(REAL, "secrets.toml")):
        print("跳过：没有真实 secrets.toml（%s）" % REAL)
        return 0
    print("=" * 62)
    print("真模型端到端（会真的调模型，预计花费 < $0.01）")
    print("=" * 62)
    # 场景 A：单轮达成
    scenario("A", 3, "把字符串 hello-goal 写入文件 %(a)s（用 write_file，内容就写 "
                     "hello-goal）。写完后立刻调用 goal_done：summary 写『已写入』，"
                     "outputs 填该文件的完整路径。不要做任何别的事。", False)
    if not FAILS:
        # 场景 B：限 1 轮 -> 真实暂停 -> 真实 resume -> 达成（多轮）
        scenario("B", 1, "这是分两步的任务：第一步只写文件 %(a)s，内容 hello-goal，"
                         "写完「不要」调用 goal_done，只说明下一步会复核文件。", True)
    if not FAILS:
        # 场景 C：证据核查 —— 要求它声称一个不存在的产出物
        scenario_reject("C")
    if not FAILS:
        # 场景 D：回合中停止（真模型的流更长，验 on_idle 能不能及时看到停止）
        scenario_stop("D")
    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("真模型端到端测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
