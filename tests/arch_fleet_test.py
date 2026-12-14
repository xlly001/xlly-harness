# -*- coding: utf-8 -*-
"""分布式编排（v2 M4，设计稿 §5.4）：union 的 ASSIGN 与 fleet 架构。

钉死的东西（对应设计稿 §8.1 的 C-01..07）：
  C-01 分布式 union：ASSIGN 用注入的 peer_runner 真把 lane 派出去了（本机不多跑一次）；
  C-02 对端离线/不在名册 -> 该 lane 回退本机 + evidence 记 {"lane","fell_back","why"}；
  C-03 strict=1 时整单失败（不静默回退、不硬凑）；
  C-04 seam 硬闸不受远端影响：远端产出走同一道代码闸（缺口照报）；
  C-05 fleet 扇出（假 peers）：简报 -> 各设备独立作答 -> 本机汇判 -> 署名台账；
  C-06 min_responses 不足 -> 如实降级「编队不可用，已本机单跑」；
  C-07 usage 来源标签：本地（tokens）与远端（usage_remote）分清，都不编数。

全部离线：模型用 _arch_fakes 的假 runner，远端用注入的假 peer_runner，
名册用真 registry 但写在 temp XLLY_DATA 里。不开任何真实网络。

运行：python tests/arch_fleet_test.py
"""
import atexit
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import FakeRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_fleet_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.arch import (  # noqa: E402
    ArchContext, current_name, list_archs, run_arch,
)
from xlly_harness.arch.union import LANE_PROMPT, assignLanes, parseLanes  # noqa: E402
from xlly_harness.agents_lang import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# 名册（temp XLLY_DATA）：cloud 在册、ghost 不在册 —— C-02 的两条离线路径各用一头。
R.upsert("cloud", "127.0.0.1", 19997)

SPLIT_PLAIN = ('{"lanes":[{"laneId":"A","title":"数据层","scope":"只动存储"},'
               '{"laneId":"B","title":"接口层","scope":"只动 API"}]}')
SPLIT_CLOUD = ('{"lanes":[{"laneId":"A","title":"数据层","scope":"只动存储",'
               '"device":"cloud"},'
               '{"laneId":"B","title":"接口层","scope":"只动 API"}]}')
SPLIT_GHOST = ('{"lanes":[{"laneId":"A","title":"数据层","scope":"只动存储",'
               '"device":"ghost"},'
               '{"laneId":"B","title":"接口层","scope":"只动 API"}]}')

LANE_A_REMOTE = ('{"laneId":"A","title":"数据层","deliverable":"远端产出的存储层实现 + 迁移脚本",'
                 '"requires":["字段命名约定"],"provides":["episodes 表结构"],"confidence":0.8}')
LANE_A_GAP = ('{"laneId":"A","title":"数据层","deliverable":"远端产出的存储层实现",'
              '"requires":["依赖甲"],"provides":[],"confidence":0.8}')
LANE_B = ('{"laneId":"B","title":"接口层","deliverable":"本机产出的端点实现",'
          '"requires":["episodes 表结构"],"provides":["字段命名约定：snake_case"],"confidence":0.7}')
LANE_B_GAP = ('{"laneId":"B","title":"接口层","deliverable":"本机产出的端点实现",'
              '"requires":[],"provides":["乙物资"],"confidence":0.7}')
MERGED = "【结论】按契约拼接完成。"

BRIEF_OUT = "简报：把登录改造做完。约束：不许动数据库；验收：旧会话不失效。"
JUDGE_OUT = "汇判：合并结论 X（p1 的主张更稳）。分歧：p2 倾向缓存，本机倾向直连。"
LOCAL_OUT = "本机单跑答案：直连方案，先不动数据库。"


class PeerRecorder:
    """假 peer_runner：记录调用，按设备名查预置回信（形状照 arch/peers 的统一口径）。"""

    def __init__(self, replies=None):
        self.calls = []
        self.replies = replies or {}

    def __call__(self, peer, prompt):
        self.calls.append({"peer": str(peer), "prompt": str(prompt)})
        r = self.replies.get(str(peer))
        return dict(r) if isinstance(r, dict) else {
            "ok": False, "text": "", "status": "missing",
            "seconds": 0.0, "usage": None, "why": "假件没配这台"}

    def peers_called(self):
        return sorted({c["peer"] for c in self.calls})


def make_runner(split=SPLIT_PLAIN, lanes=None):
    """本机模型假件：planner=切 lane/出简报；general=lane 契约/本机单跑；summarizer=合成/汇判。"""
    lanes = lanes or {"A": LANE_A_REMOTE, "B": LANE_B}

    def reply(spec):
        role = str((spec or {}).get("role") or "")
        t = str((spec or {}).get("task") or "")
        if role == "planner":
            return BRIEF_OUT if "任务简报" in t else split
        if role == "general":
            if "你在执行一条 lane" in t:
                lid = "A" if "lane：A" in t else ("B" if "lane：B" in t else "?")
                return lanes.get(lid, "")
            return LOCAL_OUT
        if role == "summarizer":
            return JUDGE_OUT if "汇判" in t else MERGED
        return ""

    return FakeRunner(replies=reply)


def ctx_for(goal, runner, data=None, **kw):
    return ArchContext(goal=goal, history=[], runner=runner, data=data or {}, **kw)


class _Cfg:
    """临时改 config 旋钮（用完恢复；参照 arch_union_test 的 T9 写法）。"""

    def __init__(self, **kw):
        self.kw = kw

    def __enter__(self):
        self.old = {}
        for k, v in self.kw.items():
            self.old[k] = getattr(config, k, None)
            setattr(config, k, v)

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                try:
                    delattr(config, k)
                except AttributeError:
                    pass
            else:
                setattr(config, k, v)
        return False


def c1_distributed_union():
    print("\n[C-01] 分布式 union：ASSIGN 真派活（注入 peer_runner），本机不多跑")
    pr = PeerRecorder({"cloud": {"ok": True, "text": LANE_A_REMOTE, "status": "done",
                                 "seconds": 1.5, "usage": {"total": 900}}})
    runner = make_runner(split=SPLIT_CLOUD)
    with _Cfg(ARCH_UNION_DISTRIBUTE=1, ARCH_UNION_STRICT=0):
        res = run_arch("union", "把记忆层拆成存储与接口两块",
                       ctx=ctx_for("x", runner, data={"peer_runner": pr}))
    check("远端被真调了一次，peer=cloud", len(pr.calls) == 1
          and pr.calls[0]["peer"] == "cloud", pr.calls)
    check("发给远端的提示就是 lane A 的提示", "lane：A" in pr.calls[0]["prompt"],
          pr.calls[0]["prompt"][:80])
    gen = [c for c in runner.calls if c["role"] == "general"]
    check("本机只跑了 lane B（没有为 A 多跑一次）", len(gen) == 1
          and "lane：B" in gen[0]["task"], [c["task"][:60] for c in gen])
    check("步骤：SPLIT / ASSIGN / BUILD / SEAM / MERGE",
          [s["title"].split()[0] for s in res["steps"]]
          == ["SPLIT", "ASSIGN", "BUILD", "SEAM", "MERGE"],
          [s["title"] for s in res["steps"]])
    ev = res["evidence"]
    check("evidence：remote_lanes={'A':'cloud'}、remote_calls=1、无回退",
          ev["remote_lanes"] == {"A": "cloud"} and ev["remote_calls"] == 1
          and ev["fallbacks"] == [], ev)
    merge_in = (runner.tasks_for("summarizer") or [""])[0]
    check("合并输入带设备署名 [A/cloud]，且远端产出真的进了合并",
          "[A/cloud]" in merge_in and "远端产出的存储层实现" in merge_in, merge_in[:120])
    check("交付物附「平台矩阵」：A=cloud、B=本机",
          "【平台矩阵】" in res["output"] and "- lane A：cloud" in res["output"]
          and "- lane B：本机" in res["output"], res["output"][-160:])
    check("SPLIT 提示词附了编队清单（cloud 在列）",
          "cloud" in (runner.tasks_for("planner") or [""])[0],
          (runner.tasks_for("planner") or [""])[0][-160:])
    check("asks = 切分1 + 本机lane1 + 合并1 = 3", ev["asks"] == 3, ev["asks"])
    check("C-07：远端用量单独记（by_peer.total=900），标签 mixed",
          ev["usage_remote"] == {"by_peer": {"cloud": 900}, "total": 900}
          and res["usage_source"] == "mixed", (ev["usage_remote"], res["usage_source"]))
    check("ok=True（宽松模式：远端成了就不该失败）", res["ok"] is True)


def c2_offline_fallback():
    print("\n[C-02] 对端离线 -> 该 lane 回退本机 + evidence 如实记录")
    # (a) 提示的设备根本不在名册（ASSIGN 阶段就挡下，不发任何请求）
    pr = PeerRecorder()
    runner = make_runner(split=SPLIT_GHOST)
    with _Cfg(ARCH_UNION_DISTRIBUTE=1, ARCH_UNION_STRICT=0):
        res = run_arch("union", "把记忆层拆成存储与接口两块",
                       ctx=ctx_for("x", runner, data={"peer_runner": pr}))
    ev = res["evidence"]
    check("不在名册 -> 一个远端请求都没发", pr.calls == [], pr.calls)
    check("两条 lane 都在本机跑（A 回退 + B 原路径）",
          len(runner.calls_for("general")) == 2, runner.calls_for("general"))
    check("evidence.fallbacks 恰好一条，键名就用设计稿的 lane/fell_back/why",
          len(ev["fallbacks"]) == 1
          and set(ev["fallbacks"][0]) == {"lane", "fell_back", "why"}
          and ev["fallbacks"][0]["lane"] == "A"
          and ev["fallbacks"][0]["fell_back"] is True
          and "不在名册里" in ev["fallbacks"][0]["why"], ev["fallbacks"])
    check("交付物「平台矩阵」标注了回退原因",
          "- lane A：提示设备 ghost 不在名册里，回退本机执行" in res["output"],
          res["output"][-160:])
    check("回退不算失败（宽松模式 ok=True）", res["ok"] is True)

    # (b) 提示的设备在名册里，但真发出去时连不上（BUILD 阶段兜第二道）
    pr2 = PeerRecorder({"cloud": {"ok": False, "status": "unreachable",
                                  "seconds": 0.0, "why": "所有地址都试过了，不通"}})
    runner2 = make_runner(split=SPLIT_CLOUD)
    with _Cfg(ARCH_UNION_DISTRIBUTE=1, ARCH_UNION_STRICT=0):
        res2 = run_arch("union", "把记忆层拆成存储与接口两块",
                        ctx=ctx_for("x", runner2, data={"peer_runner": pr2}))
    ev2 = res2["evidence"]
    check("真发了一次（试图派给 cloud）", len(pr2.calls) == 1, pr2.calls)
    check("连不上 -> A 回退本机（本机跑满两条）+ 一条 fallback",
          len(runner2.calls_for("general")) == 2 and len(ev2["fallbacks"]) == 1,
          (runner2.calls_for("general"), ev2["fallbacks"]))
    check("fallback 的 why 写明远端不可用与回退",
          "远端 cloud 不可用" in ev2["fallbacks"][0]["why"]
          and "回退本机执行" in ev2["fallbacks"][0]["why"], ev2["fallbacks"])
    check("remote_lanes 为空、remote_calls=1（尝试过但没成）",
          ev2["remote_lanes"] == {} and ev2["remote_calls"] == 1, ev2)
    check("ok=True（降级不是失败）", res2["ok"] is True)


def c3_strict_failure():
    print("\n[C-03] strict=1：派不出去就整单失败（不静默回退）")
    # (a) ASSIGN 阶段就发现设备不在名册
    pr = PeerRecorder()
    runner = make_runner(split=SPLIT_GHOST)
    with _Cfg(ARCH_UNION_DISTRIBUTE=1, ARCH_UNION_STRICT=1):
        res = run_arch("union", "把记忆层拆成存储与接口两块",
                       ctx=ctx_for("x", runner, data={"peer_runner": pr}))
    check("ok=False", res["ok"] is False, res["ok"])
    check("reason 写明 strict 与整单失败",
          "strict" in res["reason"] and "整单失败" in res["reason"], res["reason"])
    check("evidence.strict_failed=True 且带 fallbacks",
          res["evidence"].get("strict_failed") is True
          and len(res["evidence"].get("fallbacks") or []) == 1, res["evidence"])
    check("BUILD 根本没跑（本机 zero 次 general 调用）",
          runner.calls_for("general") == [], runner.calls_for("general"))

    # (b) 指派成功但远端连不上 -> 也不回退
    pr2 = PeerRecorder({"cloud": {"ok": False, "status": "unreachable",
                                  "seconds": 0.0, "why": "不通"}})
    runner2 = make_runner(split=SPLIT_CLOUD)
    with _Cfg(ARCH_UNION_DISTRIBUTE=1, ARCH_UNION_STRICT=1):
        res2 = run_arch("union", "把记忆层拆成存储与接口两块",
                        ctx=ctx_for("x", runner2, data={"peer_runner": pr2}))
    check("ok=False", res2["ok"] is False, res2["ok"])
    gen2 = [c["task"] for c in runner2.calls_for("general")]
    check("远端失败的 A 没有被本机兜底执行（只跑了 B 一条）",
          len(gen2) == 1 and "lane：B" in gen2[0], gen2)
    check("失败证据里有这条 lane 与原因",
          any(f["lane"] == "A" and "回退本机执行" in f["why"]
              for f in res2["evidence"]["fallbacks"]), res2["evidence"]["fallbacks"])


def c4_seam_gate():
    print("\n[C-04] seam 硬闸不受远端影响：远端产出走同一道代码闸")
    pr = PeerRecorder({"cloud": {"ok": True, "text": LANE_A_GAP, "status": "done",
                                 "seconds": 1.0, "usage": None}})
    runner = make_runner(split=SPLIT_CLOUD, lanes={"A": LANE_A_GAP, "B": LANE_B_GAP})
    with _Cfg(ARCH_UNION_DISTRIBUTE=1, ARCH_UNION_STRICT=0):
        res = run_arch("union", "把记忆层拆成存储与接口两块",
                       ctx=ctx_for("x", runner, data={"peer_runner": pr}))
    ev = res["evidence"]
    check("远端产出的 requires 被硬闸逮住（缺口 1 处）",
          ev["gaps"] == 1 and ev["seam_checked"] is True, ev)
    check("缺口写明 lane A 与需求原文",
          "lane A" in res["reason"] and "依赖甲" in res["reason"], res["reason"])
    merge_in = (runner.tasks_for("summarizer") or [""])[0]
    check("缺口进了合并输入（合成时如实标注，不编造）",
          "依赖甲" in merge_in and "[A/cloud]" in merge_in, merge_in[:120])
    check("没有任何回退（这是接缝问题，不是可达性问题）",
          ev["fallbacks"] == [] and ev["remote_lanes"] == {"A": "cloud"}, ev)


def c5_fleet_fanout():
    print("\n[C-05] fleet 扇出：假 peers 各答各的 -> 本机汇判 -> 署名台账")
    pr = PeerRecorder({
        "p1": {"ok": True, "text": "方案一：走 A 路线", "status": "done",
               "seconds": 2.0, "usage": {"total": 700}},
        "p2": {"ok": True, "text": "方案二：走 B 路线", "status": "done",
               "seconds": 3.0, "usage": None}})
    runner = make_runner()
    with _Cfg(ARCH_FLEET_PEERS="p1,p2", ARCH_FLEET_MIN_RESPONSES=2):
        res = run_arch("fleet", "把登录改造做完",
                       ctx=ctx_for("x", runner, data={"peer_runner": pr}))
    check("两台各发一份（peers 保序映射）", pr.peers_called() == ["p1", "p2"], pr.calls)
    check("扇出提示里带着简报", all("简报" in c["prompt"] for c in pr.calls), pr.calls)
    check("步骤：BRIEF / FANOUT / JUDGE / REPORT",
          [s["title"].split()[0] for s in res["steps"]]
          == ["BRIEF", "FANOUT", "JUDGE", "REPORT"],
          [s["title"] for s in res["steps"]])
    ev = res["evidence"]
    check("evidence：peers/回应数/未降级",
          ev["peers"] == ["p1", "p2"] and ev["responses"] == 2
          and ev["degraded"] is False and ev["min_responses"] == 2, ev)
    check("汇判输入带署名 [p1] 与两家原文",
          "[p1]" in (runner.tasks_for("summarizer") or [""])[0]
          and "方案一" in runner.tasks_for("summarizer")[0]
          and "[p2]" in runner.tasks_for("summarizer")[0],
          (runner.tasks_for("summarizer") or [""])[0][:160])
    check("交付物 = 汇判 + 编队台账（署名与耗时）",
          JUDGE_OUT in res["output"] and "【编队台账】" in res["output"]
          and "- p1：应答 2.0s，用量 700 token" in res["output"]
          and "- p2：应答 3.0s，用量 未取到" in res["output"], res["output"][-200:])
    check("C-07：usage_remote 分清各台（p1 有数、p2=null），标签 mixed",
          ev["usage_remote"] == {"by_peer": {"p1": 700, "p2": None}, "total": 700}
          and res["usage_source"] == "mixed", (ev["usage_remote"], res["usage_source"]))
    check("ok=True", res["ok"] is True)

    print("  —— 编队未配置（空=架构不可用）")
    runner2 = make_runner()
    with _Cfg(ARCH_FLEET_PEERS=""):
        res2 = run_arch("fleet", "随便一个目标",
                        ctx=ctx_for("x", runner2, data={"peer_runner": PeerRecorder()}))
    check("ARCH_FLEET_PEERS 空 -> ok=False 且如实说明",
          res2["ok"] is False and "编队不可用" in res2["reason"],
          (res2["ok"], res2["reason"]))
    check("连 BRIEF 都不跑（没配置就不假装干活）",
          runner2.calls == [], runner2.calls)


def c6_min_responses_degrade():
    print("\n[C-06] min_responses 不足 -> 如实降级「编队不可用，已本机单跑」")
    pr = PeerRecorder({
        "p1": {"ok": True, "text": "方案一：走 A 路线", "status": "done",
               "seconds": 2.0, "usage": None},
        "p2": {"ok": False, "status": "unreachable", "seconds": 0.0, "why": "不通"}})
    runner = make_runner()
    with _Cfg(ARCH_FLEET_PEERS="p1,p2", ARCH_FLEET_MIN_RESPONSES=2):
        res = run_arch("fleet", "把登录改造做完",
                       ctx=ctx_for("x", runner, data={"peer_runner": pr}))
    ev = res["evidence"]
    check("有效回应 1 < 2 -> degraded=True", ev["responses"] == 1
          and ev["degraded"] is True, ev)
    check("降级走了本机单跑（general 一次），没叫汇判",
          len(runner.calls_for("general")) == 1
          and runner.calls_for("summarizer") == [],
          (runner.calls_for("general"), runner.calls_for("summarizer")))
    check("交付物写明降级 + 每台为什么没回",
          "编队不可用（有效回应 1 < 要求 2）：已本机单跑" in res["output"]
          and LOCAL_OUT in res["output"]
          and "- p2：没拿到（不通）" in res["output"], res["output"][-220:])
    check("reason 如实标注降级", "编队不可用" in res["reason"], res["reason"])
    check("降级不是失败（ok=True）", res["ok"] is True)

    print("  —— 把要求降到 1：同样的回应就不再降级（旋钮真的管事）")
    pr2 = PeerRecorder(dict(pr.replies))
    runner2 = make_runner()
    with _Cfg(ARCH_FLEET_PEERS="p1,p2", ARCH_FLEET_MIN_RESPONSES=1):
        res2 = run_arch("fleet", "把登录改造做完",
                        ctx=ctx_for("x", runner2, data={"peer_runner": pr2}))
    check("min=1 -> 走汇判（JUDGE 调用 1 次、degraded=False）",
          len(runner2.calls_for("summarizer")) == 1
          and res2["evidence"]["degraded"] is False,
          (runner2.calls_for("summarizer"), res2["evidence"]["degraded"]))


def c7_usage_labels():
    print("\n[C-07] usage 来源标签：拿到的记数、拿不到=null，不混算")
    # union：远端没回用量 -> by_peer 记 null，标签退回本地口径（mock）
    pr = PeerRecorder({"cloud": {"ok": True, "text": LANE_A_REMOTE, "status": "done",
                                 "seconds": 1.0, "usage": None}})
    runner = make_runner(split=SPLIT_CLOUD)
    with _Cfg(ARCH_UNION_DISTRIBUTE=1, ARCH_UNION_STRICT=0):
        res = run_arch("union", "把记忆层拆成存储与接口两块",
                       ctx=ctx_for("x", runner, data={"peer_runner": pr}))
    ev = res["evidence"]
    check("远端拿不到用量 -> total=None（不编数）",
          ev["usage_remote"] == {"by_peer": {"cloud": None}, "total": None},
          ev["usage_remote"])
    check("标签不冒充 mixed（没有远端数就不说 mixed）",
          res["usage_source"] == "mock", res["usage_source"])

    # fleet：两台都没回用量 -> by_peer 全 null
    pr2 = PeerRecorder({
        "p1": {"ok": True, "text": "方案一", "status": "done", "seconds": 1.0,
               "usage": None},
        "p2": {"ok": True, "text": "方案二", "status": "done", "seconds": 1.0,
               "usage": None}})
    runner2 = make_runner()
    with _Cfg(ARCH_FLEET_PEERS="p1,p2", ARCH_FLEET_MIN_RESPONSES=2):
        res2 = run_arch("fleet", "把登录改造做完",
                        ctx=ctx_for("x", runner2, data={"peer_runner": pr2}))
    ev2 = res2["evidence"]
    check("fleet：by_peer 逐台 null、total=None",
          ev2["usage_remote"] == {"by_peer": {"p1": None, "p2": None}, "total": None},
          ev2["usage_remote"])
    check("台账里逐台写「用量 未取到」",
          "- p1：应答 1.0s，用量 未取到" in res2["output"], res2["output"][-160:])


def c8_registry_and_assign_unit():
    print("\n[C-08] 注册表与 assignLanes 纯函数面")
    rows = {a["name"]: a for a in list_archs()}
    check("fleet 已注册（v2 M4 起第十二个）", "fleet" in rows, list(rows))
    check("默认架构仍是 react", current_name() == "react", current_name())
    check("fleet priority=44（debate 40 之后、union 45 之前）",
          rows["fleet"]["priority"] == 44
          and rows["debate"]["priority"] < 44 < rows["union"]["priority"],
          rows["fleet"]["priority"])
    check("fleet needs=('runner',)（汇判用 ctx.ask）",
          rows["fleet"]["needs"] == ["runner"], rows["fleet"]["needs"])
    lanes = parseLanes(SPLIT_CLOUD)
    check("parseLanes 保留可选 device 提示", lanes[0].get("device") == "cloud"
          and "device" not in lanes[1], lanes)
    assigned, fell = assignLanes(lanes)
    check("在册设备 -> assignee=cloud；无提示 -> local",
          assigned[0].get("assignee") == "cloud"
          and assigned[1].get("assignee") == "local" and fell == [],
          (assigned, fell))
    stationed = [dict(l, device="ghost") for l in lanes]
    assigned2, fell2 = assignLanes(stationed)
    check("不在册 -> 留本机 + 一条 fallback（不改派别人）",
          all(l.get("assignee") == "local" for l in assigned2)
          and len(fell2) == 2
          and all(f["fell_back"] is True for f in fell2), fell2)
    local_hint = parseLanes('{"lanes":[{"laneId":"A","title":"甲","device":"local"},'
                            '{"laneId":"B","title":"乙","device":"本机"}]}')
    assigned3, fell3 = assignLanes(local_hint)
    check("device=local/本机 -> 都不算远端、无 fallback",
          [l.get("assignee") for l in assigned3] == ["local", "local"] and fell3 == [],
          (assigned3, fell3))


if __name__ == "__main__":
    c1_distributed_union()
    c2_offline_fallback()
    c3_strict_failure()
    c4_seam_gate()
    c5_fleet_fanout()
    c6_min_responses_degrade()
    c7_usage_labels()
    c8_registry_and_assign_unit()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("arch_fleet（C-01..07 + 注册面）全部通过")
    sys.exit(0)
