"""union 架构：多工位联合 —— 切 lane 分工推进，接缝检查（纯代码）后合成。

[2026-10-11 新增] 架构层第五个成员（priority 45）。与 debate 的差异不是措辞差异，
是**结构**差异：
  · debate 把**同一个问题**发给多个角色，产出互相覆盖，靠裁决收敛 —— 冗余结构；
  · union 把**一个目标**切成互补 lane，产出互不覆盖，靠接口对齐拼接 —— 分解结构。
  两者怕的失败也不同：debate 怕「共识假象」，union 怕「接缝断裂」。

本架构唯一不依赖模型判断的地方是 SEAM：lane 契约里的 requires/provides 让
「接口一致性」可以用代码算出来（seamCheck），不必再求模型自觉 —— 现有四个架构
全部把一致性交给模型，这里插一道硬闸。

四阶段：SPLIT -> BUILD -> SEAM -> MERGE（设计见 docs/union_arch_design.md）。

退化路径（三条都不抛异常，理由如实写在 reason/evidence 里）：
  · SPLIT 解析不出 lane   -> 退化为单 lane，照常走完，**不算失败**；
  · BUILD 产出不是 JSON   -> 降级为纯文本，confidence 记 0.3，evidence 记 unstructured；
  · MERGE 返回空/失败串   -> 用各 lane 产出做兜底拼装（不编造缺口内容）。

BUILD 阶段默认**串行**（行为与首版一致），可用 `ARCH_UNION_CONCURRENCY`（默认 1）开并发：

  · `ctx.ask` 的**数据**副作用（records 追加、usage 累加、spec 编号）已在 `ArchContext`
    里用一把 RLock 护住 —— 并发 lane 不会丢记录、不会重号、用量不会算少（有测试）；
  · **唯一额外要求**：`ctx.emit` 在并发模式下会被**多线程调用**，hook 必须能容忍
    （行内渲染按行打印，安全；第三方 hook 需自行确认）；
  · 并行时 budget 按**整段聚合**计量（逐条 delta 在并发下无意义，硬凑就是假数）；
  · 收集时按 **lane 顺序**（`ex.map` 保序），所以产出/证据与串行一致 —— 只有耗时变短。

[v2 M4·设计稿 §5.4.1] 开了 `ARCH_UNION_DISTRIBUTE=1` 时多一个 **ASSIGN** 阶段
（SPLIT 后、BUILD 前）：SPLIT 提示词附编队清单（只读缓存，不发网），planner 可给
每条 lane 一个可选 `"device"` 提示；代码用 `router.rank_peers` 校验后定 assignee
（**模型只是建议，指派是代码定的**）。BUILD 里 assignee=远端 的 lane 走注入的
`ctx.data["peer_runner"]`（默认实现 = `arch/peers.default_peer_runner`，底层
transport.delegate）。对端不可达/被拒/超时 -> 该 lane **回退本机**，evidence 记
`{"lane","fell_back","why"}`，交付物附「平台矩阵」段如实列出；`ARCH_UNION_STRICT=1`
时改为整单失败（如实报错，不硬凑）。**默认关**：不开时与旧行为逐字节一致。
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor

from .base import ArchBase, ArchContext, make_result
from .peers import default_peer_runner, roster_text

MIN_LANES = 2
MAX_LANES = 4

SPLIT_PROMPT = """把下面这个目标切成 {minLanes}~{maxLanes} 条**互补的 lane**。

目标：{goal}

切分要求：
- 每条 lane 解决目标的一个**不同部分**，边界不重叠 —— 不要两条 lane 干同一件事；
- 每条 lane 应能独立推进，不依赖别人先做完；
- 宁可切 2 条分明的，不要切 4 条互相踩的。

只输出 JSON，不要解释：
{{"lanes":[{{"laneId":"A","title":"短标题","scope":"这条 lane 负责什么、不管什么"}}]}}
{deviceBlock}"""

DEVICE_BLOCK = """补充 · 本机已开跨设备编队：某条 lane 若有**明确理由**放到别的设备跑，
可在它的 JSON 里加一个**可选**字段 "device"（值必须是下面清单里的名字）；
没有明确理由就填 "local" 或省略 —— 不要为分工而分工。
可用设备：
{roster}"""

LANE_PROMPT = """你在执行一条 lane。

总目标：{goal}
你的 lane：{laneId} {title}
边界：{scope}
其他 lane 在同时推进（不交错边界）：{others}

给出你的产出。只输出 JSON，不要解释：
{{"laneId":"{laneId}","title":"{title}","deliverable":"你的具体产出，要能直接被人用",
"requires":["你需要别人提供的东西，没有就空数组"],
"provides":["你能提供给别人用的东西"],
"confidence":0.0}}

confidence 按真实把握填，证据薄就填 0.4，不要一律填 0.9。
"""

MERGE_PROMPT = """把下面几条 lane 的产出合成为一个结果。

目标：{goal}

各 lane 产出：
{laneText}

接缝缺口（下游需要但上游没提供的）：
{gaps}

要求：
- 把各 lane 的产出拼成一个能直接交付的结果，按逻辑顺序组织，不要逐条罗列；
- 明确写出哪些部分来自哪条 lane；
- 缺口处说明「此处缺少 X」，不要编造填补；
- 若两条 lane 的产出互相矛盾，指出来并说明你倾向哪边、为什么。
"""


def stripFence(text: str) -> str:
    """剥掉模型习惯套的 ```json 围栏。"""
    s = str(text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    return (m.group(1) if m else s).strip()


def parseJson(text: str):
    """尽力解析模型输出里的 JSON。失败返回 None，调用方降级，**不抛**。"""
    try:
        return json.loads(stripFence(text))
    except Exception:                                            # noqa: BLE001
        return None


def parseLanes(text: str) -> list:
    """取出 lane 列表并规范化字段。解析不出来（或不足 2 条）返回空列表。"""
    data = parseJson(text) or {}
    lanes = data.get("lanes") if isinstance(data, dict) else None
    if not isinstance(lanes, list):
        return []
    out = []
    for item in lanes:
        if not isinstance(item, dict):
            continue        # 垃圾条目不该占 lane 名额（先切片再过滤会把名额吃掉）
        if len(out) >= MAX_LANES:
            break
        default_id = chr(ord("A") + len(out))
        lid = str(item.get("laneId") or default_id).strip() or default_id
        title = str(item.get("title") or "").strip() or ("lane " + lid)
        scope = str(item.get("scope") or "").strip()
        rec = {"laneId": lid, "title": title, "scope": scope}
        # [v2 M4] 可选设备提示：只在模型真的给了才带上（开 ASSIGN 时是建议，
        # 关着时这个字段无人消费 —— 对旧行为零影响）。
        dev = str(item.get("device") or "").strip()
        if dev:
            rec["device"] = dev
        out.append(rec)
    return out if len(out) >= MIN_LANES else []


def _asList(value) -> list:
    """把 requires/provides 统一成字符串列表（模型有时给字符串、有时给 null）。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(x) for x in value if str(x or "").strip()]
    return [str(value)]


def seamCheck(lanes: list) -> list:
    """接缝检查（**纯代码，不调模型**）：requirement 找不到别的 lane 认领即缺口。

    覆盖判定用关键词双向包含（`need in provide` 或 `provide in need`），
    不追求语义精确 —— 这里只负责**指出可能的缺口**，真伪由合成者复核。
    有意选择"宁可误报、不要漏报"：漏报会让缺口在交付物里静默。
    已知限制：表述不同但语义相同的 requires/provides 会被误判为缺口；
    若误报过多，下一步该接词向量，而不是继续堆关键词（见 docs 的待办）。
    """
    providesBy = {}
    for lane in lanes or []:
        if not isinstance(lane, dict):
            continue
        lid = str(lane.get("laneId") or "?")
        for p in _asList(lane.get("provides")):
            providesBy.setdefault(lid, []).append(str(p))

    gaps = []
    for lane in lanes or []:
        if not isinstance(lane, dict):
            continue
        lid = str(lane.get("laneId") or "?")
        for need in _asList(lane.get("requires")):
            needText = str(need).strip()
            if not needText:
                continue
            hit = False
            for otherId, items in providesBy.items():
                if otherId == lid:
                    continue          # 自己声明提供的不算"接缝被接上"
                for p in items:
                    if needText in p or p in needText:
                        hit = True
                        break
                if hit:
                    break
            if not hit:
                gaps.append("lane %s 需要「%s」，但没有任何 lane 声明提供它"
                            % (lid, needText))
    return gaps


def _parse_lane_item(lane: dict, raw: str) -> dict:
    """把一条 lane 的原始产出规范化成契约字典（远端产出与本地产出同一口径）。"""
    item = parseJson(raw)
    if not isinstance(item, dict) or not str(item.get("deliverable") or "").strip():
        item = {"laneId": lane["laneId"], "title": lane["title"],
                "deliverable": str(raw or "").strip()[:2000],
                "requires": [], "provides": [],
                "confidence": 0.3, "_unstructured": True}
    item["laneId"] = str(item.get("laneId") or lane["laneId"])
    item["title"] = str(item.get("title") or lane["title"])
    item["requires"] = _asList(item.get("requires"))
    item["provides"] = _asList(item.get("provides"))
    return item


def assignLanes(lanes: list) -> tuple:
    """ASSIGN（v2 M4）：给每条 lane 定 assignee（代码决定，模型只是建议）。

    返回 `(new_lanes, fallbacks)`；fallbacks 条目形如
    `{"lane": id, "fell_back": True, "why": "..."}`。

    规则（只做**路由校验**：读名册与 caps 缓存，不发网络请求）：
      · 无 device 提示 / "local" / 本机名 -> assignee="local"；
      · 提示的设备在名册里、且 `router.rank_peers` 没把它排除 -> assignee=该设备；
      · 提示的设备不在名册 / 已停用 / 探活离线 -> 留本机并记 fallback。
        有意**不改派给别人**：提示通常带着「为什么是它」的语义（平台/数据在那边），
        乱改派比留本机更不诚实。真不可达在 BUILD 阶段还会再兜一次。
    """
    out, fell = [], []
    try:
        from ..agents_lang import caps as _Caps
        from ..agents_lang import registry as R
        from ..agents_lang import router as _router
        me = R.self_name()
        peers = []
        for p in R.list_peers():
            nm = str((p or {}).get("name") or "")
            if nm and nm != me:
                peers.append(p or {})
        caps_by_name = {}
        for p in peers:
            nm = str(p.get("name") or "")
            try:
                caps_by_name[nm] = _Caps.cached(nm) or {}
            except Exception:                                    # noqa: BLE001
                caps_by_name[nm] = {}
        ranked = _router.rank_peers(peers, caps_by_name)
        alive = [str(r.get("name") or "") for r in ranked if r.get("score") is not None]
        known = set(str(p.get("name") or "") for p in peers)
    except Exception as e:                                       # noqa: BLE001
        for lane in lanes or []:
            out.append(dict(lane, assignee="local"))
        for lane in (lanes or []):
            dev = str(lane.get("device") or "").strip()
            if dev and dev.lower() != "local":
                fell.append({"lane": str(lane.get("laneId") or "?"), "fell_back": True,
                             "why": "agent's lang 不可用（%s），回退本机执行" % e})
        return out, fell
    for lane in lanes or []:
        dev = str(lane.get("device") or "").strip()
        if not dev or dev.lower() in ("local", "本机", me):
            out.append(dict(lane, assignee="local"))
            continue
        if dev in alive:
            out.append(dict(lane, assignee=dev))
            continue
        why = ("提示设备 %s 在名册里但此刻不可用（离线/已停用/已取消），回退本机执行"
               % dev) if dev in known else ("提示设备 %s 不在名册里，回退本机执行" % dev)
        out.append(dict(lane, assignee="local"))
        fell.append({"lane": str(lane.get("laneId") or "?"), "fell_back": True, "why": why})
    return out, fell


class UnionArch(ArchBase):
    name = "union"
    desc = ("多工位联合：切 lane 分工推进 -> 接缝检查(硬闸) -> 合成"
            "（分解拼接，与 debate 的冗余裁决不同）")
    priority = 45          # 排在 debate(40) 之后：先给"裁决型"，再给"拆解型"
    needs = ("runner",)    # 与其余四个架构同一口径（ctx.ask 底层就是 runner）

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        from ..agents.team_engine import Budget

        # Budget 这里只当**成本闸**用（token/时间/连续失败）；轮次不参与判定，
        # 否则四阶段流水线会被"轮次"提前掐断。轮次口径用 res["rounds"]=1 如实标注。
        budget = Budget(max_tokens=int(ctx.max_tokens or 0) or 150000,
                        max_seconds=240)
        steps = []
        asks = 0
        distribute, strict, peer_runner = self._flags(ctx)
        fallbacks = []          # 降级台账：[{"lane","fell_back","why"}]

        ctx.emit("arch_start", {"text": (
            "架构 union：切 lane 分工推进 -> 接缝检查（纯代码）-> 合成"
            "（lane 之间互不看产出，其余一切与主 Agent 相同：同一份历史、同一套工具）")})

        lanes, _asks = self._split(ctx, goal, distribute, budget, steps)
        asks += _asks

        if distribute:
            lanes, failed = self._assign(ctx, goal, lanes, strict, fallbacks, steps, asks)
            if failed is not None:
                return failed

        built, _asks, remote_calls, parallel, conc = self._build(
            ctx, goal, lanes, peer_runner, strict, budget, fallbacks)
        asks += _asks
        if strict and fallbacks:
            return self._strict_failure(goal, len(lanes), fallbacks, steps, ctx, asks)
        for item in built:
            ctx.note("lane/" + item["laneId"], str(item.get("deliverable"))[:200])
        steps.append({"title": "BUILD 各 lane 推进", "status": "done",
                      "result": "完成 %d 条" % len(built)})

        gaps = self._seam(ctx, built, steps)

        final, merged_fallback, _asks = self._merge(ctx, goal, built, gaps, budget)
        asks += _asks
        final, remote_lanes = self._append_matrix(final, built, fallbacks, distribute)
        steps.append({"title": "MERGE 合成", "status": "done",
                      "result": str(final)[:400]})

        usage_remote = self._usage_remote(built, remote_lanes, distribute)
        usage_source = ctx.usage_source()
        if distribute and usage_remote["total"]:
            # 本地模型用量在 tokens 里、远端用量单独记（§5.4.3 不混算）——标签如实
            usage_source = "mixed"

        evidence = {
            "lanes": len(lanes),
            "built": len(built),
            "asks": asks,
            "gaps": len(gaps),
            "unstructured": len([b for b in built if b.get("_unstructured")]),
            "budget_tripped": budget.tripped(),
            "budget_tokens": budget.tokens,
            "merge_fallback": merged_fallback,
            "seam_checked": True,          # 这一层唯一不靠模型的一步
            "parallel": parallel,
            "concurrency": conc,
        }
        if distribute:
            evidence.update({
                "distributed": True,
                "strict": strict,
                "remote_lanes": remote_lanes,        # laneId -> peer（远端真跑成的）
                "remote_calls": remote_calls,        # 含回退前的失败尝试
                "fallbacks": fallbacks,              # [{"lane","fell_back","why"}]
                "usage_remote": usage_remote,        # {"by_peer": {...}, "total": n|null}
            })

        return make_result(
            self.name, True, final,
            steps=steps,
            rounds=1,
            tokens=ctx.tokens(),
            usage_source=usage_source,
            reason=("；".join(gaps) if gaps else ""),
            elapsed=ctx.elapsed(),
            evidence=evidence,
        )

    @staticmethod
    def _flags(ctx) -> tuple:
        """分布式/严格模式开关与远端执行器（默认关；关着时所有分支都不进）。"""
        try:
            from .. import config as _c0
            distribute = bool(int(getattr(_c0, "ARCH_UNION_DISTRIBUTE", 0) or 0))
            strict = bool(int(getattr(_c0, "ARCH_UNION_STRICT", 0) or 0))
        except Exception:                                        # noqa: BLE001
            distribute, strict = False, False
        peer_runner = None
        if distribute:
            _data = getattr(ctx, "data", None) or {}
            peer_runner = _data.get("peer_runner") if isinstance(_data, dict) else None
            if not callable(peer_runner):
                peer_runner = default_peer_runner
        return distribute, strict, peer_runner

    def _split(self, ctx, goal, distribute, budget, steps) -> tuple:
        """阶段 1 SPLIT：切 lane；切不出来退化为单 lane（不当失败）。"""
        before = ctx.tokens()
        dev_block = ""
        if distribute:
            dev_block = DEVICE_BLOCK.format(roster=roster_text())
        splitText = ctx.ask("planner", SPLIT_PROMPT.format(
            goal=goal, minLanes=MIN_LANES, maxLanes=MAX_LANES, deviceBlock=dev_block))
        budget.tokens += max(0, ctx.tokens() - before)
        lanes = parseLanes(splitText)
        if not lanes:
            # 退化：切不出 lane 就当单 lane 处理，不当失败（验收标准之一）。
            lanes = [{"laneId": "A", "title": (goal or "")[:40],
                      "scope": "整体目标（切分失败，退化为单 lane）"}]
            ctx.note("split", "切分失败，退化为单 lane")
            ctx.emit("arch_note", {"text": "切分失败 -> 退化为单 lane（不报错）"})
        steps.append({"title": "SPLIT 切 lane",
                      "status": "done",
                      "result": " / ".join("%s:%s" % (l["laneId"], l["title"])
                                           for l in lanes)})
        ctx.note("split", json.dumps(lanes, ensure_ascii=False))
        return lanes, 1

    def _assign(self, ctx, goal, lanes, strict, fallbacks, steps, asks):
        """阶段 1.5 ASSIGN（`ARCH_UNION_DISTRIBUTE=1` 才跑）；strict 下派不出去即失败。

        返回 `(lanes, 失败结果或 None)`。
        """
        lanes, a_fell = assignLanes(lanes)
        fallbacks.extend(a_fell)
        steps.append({"title": "ASSIGN 指派设备", "status": "done",
                      "result": " / ".join(
                          "%s->%s" % (l["laneId"], l.get("assignee") or "local")
                          for l in lanes)})
        ctx.note("assign", json.dumps(
            {l["laneId"]: (l.get("assignee") or "local") for l in lanes},
            ensure_ascii=False))
        for f in a_fell:
            ctx.emit("arch_note",
                     {"text": "lane %s 派不出去：%s" % (f["lane"], f["why"])})
        if strict and fallbacks:
            return lanes, self._strict_failure(goal, len(lanes), fallbacks, steps, ctx, asks)
        return lanes, None

    def _build_one(self, lane, lanes, goal, ctx, peer_runner, strict, state) -> tuple:
        """推一条 lane：派给远端或本机，解析产出、规范化字段（不碰 budget）。

        返回 `(item|None, fallback|None, 是否发生了本机提问)`。strict 模式下
        远端失败**不回退**（item=None），由调用方统一定「整单失败」。
        """
        others = "；".join("%s=%s" % (o["laneId"], o["title"])
                           for o in lanes if o["laneId"] != lane["laneId"]) or "无"
        prompt = LANE_PROMPT.format(
            goal=goal, laneId=lane["laneId"], title=lane["title"],
            scope=lane.get("scope") or "未声明", others=others)
        peer = str(lane.get("assignee") or "").strip()
        if peer and peer != "local":
            state["remote_calls"] += 1
            ctx.emit("arch_step", {"text": "lane %s 派给设备 %s"
                                           % (lane["laneId"], peer)})
            rr = {}
            try:
                rr = peer_runner(peer, prompt)
            except Exception as e:                           # noqa: BLE001
                rr = {"ok": False, "why": "%s: %s" % (type(e).__name__, e)}
            rr = rr if isinstance(rr, dict) else {}
            if rr.get("ok") and str(rr.get("text") or "").strip():
                item = _parse_lane_item(lane, str(rr.get("text") or ""))
                item["_remote"] = peer
                item["_usage"] = (rr.get("usage")
                                  if isinstance(rr.get("usage"), dict) else None)
                return item, None, False
            fb = {"lane": lane["laneId"], "fell_back": True,
                  "why": "远端 %s 不可用（%s），回退本机执行"
                         % (peer, str(rr.get("why") or rr.get("status") or "没回信"))}
            if strict:
                return None, fb, False
            ctx.emit("arch_step",
                     {"text": "lane %s 远端不可用 -> 本机执行" % lane["laneId"]})
            item = _parse_lane_item(lane, ctx.ask("general", prompt))
            item["_fell_back_from"] = peer
            return item, fb, True
        ctx.emit("arch_step", {"text": "lane %s 推进：%s"
                                       % (lane["laneId"], lane["title"])})
        item = _parse_lane_item(lane, ctx.ask("general", prompt))
        return item, None, True

    def _build(self, ctx, goal, lanes, peer_runner, strict, budget,
               fallbacks) -> tuple:
        """阶段 2 BUILD：默认逐条串行；`ARCH_UNION_CONCURRENCY>1` 才并发（保序）。"""
        try:
            from .. import config as _c
            conc = max(1, int(getattr(_c, "ARCH_UNION_CONCURRENCY", 1) or 1))
        except Exception:                                        # noqa: BLE001
            conc = 1
        state = {"remote_calls": 0}
        parallel = bool(conc > 1 and len(lanes) > 1)
        results = []
        if parallel:
            before_all = ctx.tokens()
            with ThreadPoolExecutor(max_workers=min(conc, len(lanes))) as ex:
                results = list(ex.map(
                    lambda lane: self._build_one(lane, lanes, goal, ctx,
                                                 peer_runner, strict, state), lanes))
            # 并发下逐条 delta 互相重叠，没有意义；按整段聚合计量（不硬凑假数）
            budget.tokens += max(0, ctx.tokens() - before_all)
        else:
            for lane in lanes:
                before = ctx.tokens()
                results.append(self._build_one(lane, lanes, goal, ctx,
                                               peer_runner, strict, state))
                budget.tokens += max(0, ctx.tokens() - before)
        built = [r[0] for r in results if r[0] is not None]
        asks = sum(1 for r in results if r[2])
        for _item, fb, _did in results:
            if fb:
                fallbacks.append(fb)
        return built, asks, state["remote_calls"], parallel, conc

    def _seam(self, ctx, built, steps) -> list:
        """阶段 3 SEAM：接缝检查（硬逻辑，不调模型）。"""
        gaps = seamCheck(built)
        steps.append({"title": "SEAM 接缝检查", "status": "done",
                      "result": "缺口 %d 处" % len(gaps)})
        if gaps:
            ctx.emit("arch_note", {"text": "接缝发现 %d 处缺口（合成时如实标注，不编造）"
                                           % len(gaps)})
        return gaps

    def _merge(self, ctx, goal, built, gaps, budget) -> tuple:
        """阶段 4 MERGE：合成；模型不给力就代码兜底（merged_fallback=true）。"""
        laneText = "\n\n".join(
            "[%s%s] %s\n产出：%s\n提供：%s" % (
                b.get("laneId"),
                ("/" + str(b.get("_remote"))) if b.get("_remote") else "",
                b.get("title"),
                str(b.get("deliverable") or "")[:1500],
                "、".join(b.get("provides") or []) or "无")
            for b in built)
        gapText = "\n".join("- " + g for g in gaps) or "无"

        ctx.emit("arch_step", {"text": "合成 %d 条 lane 的产出" % len(built)})
        before = ctx.tokens()
        final = ctx.ask("summarizer", MERGE_PROMPT.format(
            goal=goal, laneText=laneText, gaps=gapText))
        budget.tokens += max(0, ctx.tokens() - before)

        merged_fallback = False
        if not str(final or "").strip() or str(final)[:6].startswith("[失败]"):
            final = self._fallback(goal, built, gaps)
            merged_fallback = True
        return final, merged_fallback, 1

    @staticmethod
    def _append_matrix(final, built, fallbacks, distribute) -> tuple:
        """[v2 M4] 交付物附「平台矩阵」：哪条 lane 在哪台、哪条回退了，一条不落。"""
        remote_lanes = {b["laneId"]: str(b.get("_remote"))
                        for b in built if b.get("_remote")}
        if distribute and (remote_lanes or fallbacks):
            lines = ["【平台矩阵】"]
            for b in built:
                lines.append("- lane %s：%s" % (b.get("laneId"),
                                                b.get("_remote") or "本机"))
            for f in fallbacks:
                lines.append("- lane %s：%s" % (f.get("lane"), f.get("why")))
            final = str(final or "") + "\n\n" + "\n".join(lines)
        return final, remote_lanes

    @staticmethod
    def _usage_remote(built, remote_lanes, distribute) -> dict:
        """远端用量：只记对端自己的 key 消耗；拿不到=null，不混算。"""
        usage_remote = {"by_peer": {}, "total": None}
        if distribute:
            for peer in sorted(set(remote_lanes.values())):
                got = 0
                for b in built:
                    if str(b.get("_remote") or "") != peer:
                        continue
                    try:
                        got += max(0, int((b.get("_usage") or {}).get("total") or 0))
                    except (TypeError, ValueError):
                        pass
                usage_remote["by_peer"][peer] = got if got > 0 else None   # 拿不到=null
            known = [v for v in usage_remote["by_peer"].values() if isinstance(v, int)]
            usage_remote["total"] = sum(known) if known else None
        return usage_remote

    def _strict_failure(self, goal, lanes_n, fallbacks, steps, ctx, asks) -> dict:
        """strict 模式：任何一条 lane 派不出去就整单失败（不静默回退、不硬凑）。"""
        why = "；".join(f.get("why") or "" for f in fallbacks) or "远端不可用"
        ctx.emit("arch_note", {"text": "ARCH_UNION_STRICT=1：%s -> 整单失败" % why})
        return make_result(
            self.name, False, "",
            steps=steps + [{"title": "STRICT 整单失败", "status": "failed",
                            "result": why}],
            rounds=1,
            tokens=ctx.tokens(),
            usage_source=ctx.usage_source(),
            reason="strict 模式：%s；整单失败（不静默回退）" % why,
            elapsed=ctx.elapsed(),
            evidence={"lanes": int(lanes_n or 0), "built": 0, "asks": asks,
                      "distributed": True, "strict_failed": True,
                      "fallbacks": fallbacks},
        )

    @staticmethod
    def _fallback(goal: str, built: list, gaps: list) -> str:
        """合成者不给力时的兜底拼装：按 lane 罗列产出，缺口如实标注。"""
        parts = []
        for b in built or []:
            parts.append("【%s %s】\n%s" % (b.get("laneId"), b.get("title"),
                                           str(b.get("deliverable") or "").strip() or "(无产出)"))
        gapBlock = ("\n".join("- " + g for g in gaps) if gaps
                    else "（接缝检查未发现缺口）")
        return ("【任务结论】\n各 lane 分工推进后按接口拼接；原目标：%s\n\n"
                "【各 lane 产出】\n%s\n\n【接缝缺口】\n%s"
                % (str(goal or "")[:200], "\n\n".join(parts) or "(无)", gapBlock))