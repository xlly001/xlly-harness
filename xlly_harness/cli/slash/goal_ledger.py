# -*- coding: utf-8 -*-
"""目标账本：结果渲染、账本、时间线、锚点、导出、校验、重置。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

import os
from ...ui import C


def _fmt_goal_result(res: dict) -> str:
    """统一渲染目标模式结果。

    [2026-10-09 新增] 原来 /goal 与模式叠加各拼一份文案，措辞已经分叉；更糟
    的是 engine 当时不返回 reason，兜底文案「达成」会把 GOAL_FAILED 也显示
    成达成。这里一处收口。

    [2026-10-11 补·账本] 结果里带上这次 run 的账本一行：run_id + 三件套是否齐全
    + 用量来源 + 单步累计峰值 + 闸门/换路次数 + "预算闸能否声称已验证"。
    一次 500k 事故里最难查的就是"这些 token 是从哪来的、闸门到底吃的是什么数"。
    """
    from ...ui import C
    ok = bool(res.get("ok"))
    state = res.get("state", "?")
    gid = res.get("goal_id", "")
    done = res.get("done", 0)
    total = res.get("total", 0)
    reason = res.get("reason") or ("目标达成" if ok else "未达成")
    color = C.GREEN if state == "GOAL_COMPLETED" else C.YELLOW
    head = ("目标 %s：" % gid) if gid else ""
    line = "%s[%s]%s %s完成 %s/%s，%s" % (color, state, C.RESET, head, done, total, reason)
    _tail = _goal_ledger_oneline(res.get("run_id", ""))
    if _tail:
        line += "\n" + _tail
    return line


def _goal_ledger_oneline(run_id: str) -> str:
    """结果后面挂一行账本摘要（拿不到就返回空串，绝不挡住主结论）。"""
    if not run_id:
        return ""
    from ...ui import C
    try:
        from ...goal_mode import ledger as _ld
        s = _ld.run_summary(run_id)
        if not s.get("attempts") and not s.get("has_end"):
            return ""
        peak = int((s.get("end") or {}).get("totals", {}).get("step_tokens", {})
                   .get("tokens") or 0)
        claim = _ld.verified_budget_claim(run_id)
        srcs = ",".join("%s×%d" % (k, v) for k, v in sorted(
            (s.get("usage_sources") or {}).items())) or "无"
        _ok3 = s["has_manifest"] and s["has_start"] and s["has_end"]
        return ("%s账本：run %s｜manifest/start/end %s｜来源 %s｜单步峰值 %d｜"
                "闸门 %d 次｜换路 %d 次｜预算闸验证：%s（%s）%s" % (
                    C.DIM, run_id, "齐全" if _ok3 else "**缺件**", srcs, peak,
                    len(s.get("gates") or []), len(s.get("reroutes") or []),
                    "通过" if claim.get("verified") else "未通过",
                    claim.get("reason", ""), C.RESET))
    except Exception:
        return ""


def _goal_ledger(arg: str = "") -> str:
    """账本查看：`/goal ledger` 列最近几次 run，`/goal ledger <run_id>` 看明细。

    [2026-10-11 新增] 用户要求"有 token 消耗与失败重试的记录可供核对"。账本
    落盘在 data/goal_runs/，这里是给人看的那一层：
      · 列表：run_id / 开始时间 / 结束状态 / 步数与重试 / 来源 / token / 闸门
      · 明细：manifest + start/end + 每次 attempt 的 token（带 usage_source）
        + 闸门与换路决策 + "预算闸能否声称已验证"的判据
    没有任何真实 usage 时如实显示 unknown，不编数、不含糊。
    """
    from ...goal_mode import ledger as _ld

    sub = str(arg or "").strip()
    if sub.lower().startswith("show "):
        sub = sub.split(maxsplit=1)[1].strip()

    if not sub or sub.lower() in ("list", "all", "列表", "全部"):
        runs = _ld.list_runs(12)
        if not runs:
            return "(还没有任何 run 账本；跑一次 /goal 就会落一份)"
        rows = ["  %-30s %-19s %-14s %-8s %-14s %s" % (
            "run_id", "开始", "结束状态", "步/重试", "来源", "token/闸门")]
        for d in runs:
            rid = d.get("run_id", "")
            s = _ld.run_summary(rid)
            srcs = ",".join(sorted((s.get("usage_sources") or {}).keys())) or "无"
            rows.append("  %-30s %-19s %-14s %-8s %-14s %s" % (
                rid, str((d.get("start") or {}).get("at_str") or "")[:19],
                str((d.get("end") or {}).get("state") or "未收口"),
                "%d/%d" % (s.get("attempts", 0), s.get("retries", 0)),
                srcs,
                "%d｜闸门%d 换路%d" % (s.get("tokens_recorded", 0),
                                     len(s.get("gates") or []),
                                     len(s.get("reroutes") or []))))
        rows.append("  用 /goal ledger <run_id> 看某一次的明细")
        return "\n".join(rows)

    rid = sub
    doc = _ld.load_run(rid)
    if not doc:
        return "[!!] 找不到 run %s（用 /goal ledger 看现有 run 列表）" % rid
    s = _ld.run_summary(rid)
    man = doc.get("manifest") or {}
    claim = _ld.verified_budget_claim(rid)
    out = []
    out.append("run %s" % rid)
    out.append("  manifest：%s｜计划 %s 步｜创建 %s%s" % (
        ("有" if s["has_manifest"] else "**缺**"),
        man.get("steps_planned_count", "?"), man.get("created", ""),
        "（续跑）" if man.get("resumed") else ""))
    out.append("  run_start：%s（写入 %d 次，幂等）｜run_end：%s" % (
        (doc.get("start") or {}).get("at_str", "**缺**"), s.get("start_hits", 0),
        ((doc.get("end") or {}).get("at_str") or "**缺**")))
    if doc.get("end"):
        out.append("  收尾：%s｜%s" % ((doc["end"].get("state") or ""),
                                    (doc["end"].get("reason") or "")[:120]))
    out.append("")
    out.append("  %-4s %-3s %-9s %-9s %-9s %-9s %s" % (
        "step", "att", "prompt", "completion", "total", "来源", "状态"))
    for a in _ld.load_steps(rid):
        if a.get("kind") != "attempt":
            continue
        out.append("  %-4s %-3s %-9s %-9s %-9s %-9s %s" % (
            a.get("step_id"), a.get("attempt"),
            a.get("prompt_tokens"), a.get("completion_tokens"),
            a.get("total_tokens"), a.get("usage_source"), a.get("status")))
    if s.get("attempts_without_usage"):
        out.append("  （%d 条没有拿到真实 usage：已如实标 unknown，估算值只进 estimated_tokens）"
                   % s["attempts_without_usage"])
    if s.get("inconsistent_totals"):
        out.append("  [!!] 账本自相矛盾 %d 条：%s" % (
            len(s["inconsistent_totals"]), s["inconsistent_totals"][:2]))
    for g in s.get("gates") or []:
        out.append("  [闸门/%s] %s" % (g.get("gate", "?"), str(g.get("reason") or "")[:140]))
    for r in s.get("reroutes") or []:
        out.append("  [换路/%s] %s｜%s -> %s｜预算余量 %s" % (
            "接受" if r.get("accepted") else "拒绝", str(r.get("reason") or "")[:100],
            r.get("old_goal", ""), "；".join(r.get("new_goal") or []) or "（空）",
            r.get("budget_remaining")))
    out.append("")
    out.append("  预算闸能否声称已验证：%s（%s）" % (
        "可以" if claim.get("verified") else "**不可以**", claim.get("reason", "")))
    return "\n".join(out)


def _goal_timeline(arg: str = "") -> str:
    """目标时间线：`/goal timeline [条数]`。

    [2026-10-20 新增] 排查"它到底经历了什么"要翻 goal_state 的 history 数组 + rounds +
    各文件日志。这里合成一行一条：开始/续跑/每轮完成/驳回/预算/中断/达成…
    只做**如实合并**（不猜日期）；坏记录跳过并计数。精确顺序请用 ledger/runlog。
    """
    from ...goal_mode import timeline as _tl
    n = 40
    try:
        if str(arg or "").strip():
            n = int(str(arg).strip())
    except Exception:                                            # noqa: BLE001
        n = 40
    try:
        return _tl.render(limit=n)
    except Exception as e:                                       # noqa: BLE001
        return "[!!] 读时间线失败：%s: %s" % (type(e).__name__, e)


def _goal_reset(arg: str = "") -> str:
    """丢弃当前目标：`/goal reset`。

    [2026-10-20 新增] 由来与 `/team reset` 同一个痛点：一次跑歪/选错目标的 PAUSED 目标
    会一直"armed"，`/goal resume` 会接着它跑；想甩掉只能手动去删 `goal_state.json`。
    这里只做"**明确由用户发起的丢弃**"：

      · 引擎正在跑（锁被占）→ **拒绝**，先让用户 `/goal stop`（不和服务端抢状态）；
      · 只是把 `armed` 置假 + 落一条 `goal_reset` 历史 + 换掉 reason，**不删任何文件** ——
        账本 / runlog / 取证包都是"这次运行发生过什么"的证据，丢弃目标 ≠ 抹掉证据；
      · 没有可丢弃的目标就明说没有（不做"假装清掉了"的成功）。
    """
    from ...agents import engine_lock as _lk
    from ...goal_mode import engine as _ge
    from ...goal_mode import state as _gs

    # 1) 引擎在跑就不动（与服务端/前台引擎共用一把锁）
    ok, info = _lk.acquire("goal")
    if not ok:
        return ("[!] 有引擎正在跑（%s），不能丢弃 —— 先 /goal stop 停下，再 /goal reset。\n%s"
                % (str((info or {}).get("kind") or "?"),
                   _lk.busy_message("goal", info or {})))
    try:
        st = _gs.load_state() or {}
        sd = _gs.selfdrive_of(st)
        if not st or (not sd and not st.get("goal")):
            return "[..] 没有可丢弃的目标（当前盘上没有 /goal 目标）"
        gid = str(st.get("goal_id") or "")
        goal = str(st.get("goal") or "")[:80]
        rnd = _gs.selfdrive_round(st)
        was = str(st.get("state") or "")
        already = (not _gs.selfdrive_armed(st)) and "丢弃" in str(st.get("reason") or "")
        if already:
            return ("[..] 这个目标已经丢弃过了（%s｜%s 轮｜状态 %s）；"
                    "要重新开始就直接 /goal \"目标\"" % (goal, rnd, was))
        # 2) 只改状态，不动文件
        if sd:
            sd["armed"] = False
            sd["next_step"] = ""
            st["selfdrive"] = sd
        _gs.set_state(st, _gs.GOAL_PAUSED,
                      "用户丢弃（/goal reset）：不再续跑；账本与日志保留可查",
                      force=True)
        _gs.note(st, "goal_reset", "用户丢弃：%s（第 %s 轮，原状态 %s）" % (goal, rnd, was))
        try:
            _gs.save_state(st)
        except Exception as e:                                   # noqa: BLE001
            return "[!!] 状态落盘失败：%s: %s（盘上仍是旧状态，丢弃没生效）" % (
                type(e).__name__, e)
        # 3) 读回确认（不做"假装成功"）
        back = _gs.load_state() or {}
        if _gs.selfdrive_armed(back):
            return "[!!] 丢弃失败：读回仍是 armed（盘上状态没改成功）"
        return ("[ok] 已丢弃目标：%s\n"
                "  原状态 %s｜第 %s 轮｜goal_id=%s\n"
                "  /goal resume 不会再接上它；账本/日志/取证包**都保留**"
                "（要证据用 /goal ledger 或 /goal export）。\n"
                "  要重新开始：直接 /goal \"目标\""
                % (goal or "（无描述）", was, rnd, gid or "（无）"))
    finally:
        try:
            _lk.release(str((info or {}).get("token") or ""))
        except Exception:                                        # noqa: BLE001
            pass


def _goal_anchor(arg: str = "") -> str:
    """账本链锚点：`/goal anchor [备注]` 打锚点并给出**可外发凭据**；
    `/goal anchor check <凭据>` 用外部保存的凭据核对当前链。

    [2026-10-20 新增] 运行级哈希链能发现"链被改/被截断"，但攻击者若把 chain.jsonl
    整个删掉、再用内部自洽的方式重造，链自己验得过。锚点把 `(笔数, 链尾哈希,
    整文件 sha256)` 另存到 chain.anchors.jsonl；**真正闭合边界靠外发**：把下面那条
    短凭据贴到聊天/邮件/另一台机器，之后本地重造就会被 check 判成"对不上"。
    """
    from ...goal_mode import ledger as _ld
    raw = str(arg or "").strip()
    # 子命令：check <凭据>
    if raw.lower().startswith("check"):
        tok = raw[len("check"):].strip()
        if not tok:
            return "/goal anchor check <凭据>（凭据由 /goal anchor 生成，形如 xly1:…）"
        r = _ld.verify_against_anchor(tok)
        head = "[ok]" if r.get("ok") else "[!!]"
        out = ["%s 凭据核对：%s" % (head, r.get("reason")),
               "  当前链条数：%s｜凭据：%s" % (r.get("chain_links"), r.get("token"))]
        if not r.get("ok"):
            out += ["", "  ⚠ 这说明链与外部保存的凭据不一致（被改/被截断/被重造）。",
                    "    请用 /goal verify 看明细，并保留现场（/goal export）后再处理。"]
        return "\n".join(out)
    note = raw
    row = _ld.anchor_chain(note)
    if not row:
        return "[!!] 打锚点失败（见 data/quiet.log）"
    tok = _ld.anchor_token(row)
    lines = ["锚点已写入：%s" % _ld.anchor_path(), "",
             "  笔数：%s｜链尾：%s…" % (row.get("links"),
                                        str(row.get("tail_hash") or "")[:16]),
             "  链文件 sha256：%s…" % str(row.get("chain_sha256") or "")[:16],
             "  时间：%s%s" % (row.get("at"),
                              ("｜备注：" + str(row.get("note"))) if row.get("note") else ""),
             "",
             "  ★ 外发凭据（复制这一行，贴到聊天/邮件/另一台机器）：",
             "    %s" % tok,
             "",
             "  以后用 /goal anchor check <那一行> 核对；若链被改/被截断/被重造，会明确报出来。",
             "  （凭据本身不含任何目标内容，只有笔数/链尾/链文件指纹/时间。）"]
    return "\n".join(lines)


def _goal_export(arg: str = "") -> str:
    """导出**取证包**：`/goal export [run_id]`。

    [2026-10-18 新增] 一次运行的可核对材料散在四处（goal_state 片段、ledger、runlog
    哈希链、校验结论）。这里一次收齐写成目录（默认 `<data>/evidence/<ts>-<run尾8>`），
    `bundle.json` 里带每个文件的 sha256 与校验结论 —— 整个包可以拷走、可以自校验
    （`bundle.verify_bundle(dir)`）。任何一步失败都如实说，不假装成功。
    """
    from ...goal_mode import bundle as _B
    rid = str(arg or "").strip()
    info = _B.export(rid)
    if not info.get("ok"):
        return "[!!] 导出失败：%s" % (info.get("reason") or "未知原因")
    lines = ["取证包已导出：%s" % info.get("out_dir"), ""]
    lines.append("  run_id：%s｜goal：%s" % (
        info.get("run_id"), (info.get("goal") or "")[:60]))
    ls = info.get("ledger_summary") or {}
    lines.append("  账本：%s 次 attempt｜tokens=%s｜来源=%s｜有 end=%s"
                 % (ls.get("attempts"), ls.get("tokens_recorded"),
                    ",".join((ls.get("usage_sources") or {}).keys()) or "unknown",
                    "是" if ls.get("has_end") else "否"))
    rl = info.get("runlog") or {}
    lines.append("  runlog 哈希链：%s（%s 条记录）%s" % (
        "通过" if rl.get("ok") else "**不通过**", rl.get("records"),
        ("｜" + str(rl.get("reason"))) if rl.get("reason") else ""))
    bc = (info.get("verify") or {}).get("budget_claim") or {}
    lines.append("  预算闸能否声称已验证：%s（%s）" % (
        "可以" if bc.get("verified") else "**不可以**", bc.get("reason") or ""))
    lines.append("  包内文件：")
    for f in info.get("files") or []:
        lines.append("    %-34s %7s B  sha256 %s…%s"
                     % (f.get("name"), f.get("bytes"),
                        str(f.get("sha256") or "")[:12],
                        "" if f.get("sha256_ok") else "  [!!] 复制后校验不一致"))
    lines.append("")
    lines.append("  自校验：bundle.verify_bundle(%r)" % info.get("out_dir"))
    return "\n".join(lines)


def _goal_verify(arg: str = "") -> str:
    """校验 runlog 哈希链：`/goal verify` 看最近几次，`/goal verify <run_id>` 看一次。

    [2026-10-18 新增] runlog（逐轮明细 + 每行哈希链 + manifest 的整文件 sha256）从
    §102 起由自续写入，但之前只有 Python API —— 人没法真正核对"这份日志有没有被改"。
    这里给终端一个可执行的校验入口：逐行重算哈希链，再对齐 manifest。
    **改过任何一行都会显示不通过并指出第几行**，这就是它的意义。
    """
    from ...goal_mode import runlog as _rl
    rid = str(arg or "").strip()
    lines = ["runlog 哈希链校验（改过任何一行都会显示不通过）", ""]
    try:
        items = _rl.list_runs(limit=20)
    except Exception as e:                                       # noqa: BLE001
        return "[!!] 读不到 runlog：%s: %s" % (type(e).__name__, e)
    shown = 0
    ok_n = bad_n = 0
    for m in items:
        mp = str(m.get("manifest_path") or "")
        if not mp:
            continue
        jp = mp[:-len(".manifest.json")] + ".jsonl"
        mid = str(m.get("run_id") or "")
        base = os.path.basename(jp)
        if rid and rid not in (mid, base) and not base.startswith(rid):
            continue
        shown += 1
        v = _rl.verify(jp)
        if v.get("ok"):
            ok_n += 1
            lines.append("  [ok] %s  %d 条记录  链尾 %s…  tokens=%s"
                         % (mid[-14:] or base[-24:], int(v.get("records") or 0),
                            str(v.get("tail_hash") or "")[:10],
                            m.get("tokens_total")))
        else:
            bad_n += 1
            lines.append("  [!!] %s  校验失败：%s"
                         % (mid[-14:] or base[-24:], v.get("reason") or "未知"))
    if not shown:
        lines.append("  （没有匹配的 runlog%s）"
                     % ("，run_id=%s" % rid if rid else ""))
    else:
        lines.append("")
        lines.append("  合计 %d 份：通过 %d，失败 %d" % (shown, ok_n, bad_n))
        lines.append("  明细文件在 data/goal_runlogs/；接口对应 mode verify（GET /mode/verify）")
    # [2026-10-20 新增] 账本哈希链：链本身是否完整 + 已封 run 的文件是否被改
    try:
        from ...goal_mode import ledger as _ld
        vc = _ld.verify_chain()
        lines.append("")
        if vc.get("ok"):
            lines.append("账本哈希链：通过（%d 个 run 已封链；未封 %d 个）"
                         % (int(vc.get("links") or 0), len(vc.get("unsealed") or [])))
        else:
            lines.append("账本哈希链：**不通过**")
            for b in (vc.get("broken") or [])[:3]:
                lines.append("  断链：%s" % b)
            for c in (vc.get("changed") or [])[:3]:
                lines.append("  被改：%s" % c)
        # [2026-10-20 修·假警报] 封链功能**上线之前**结束的 run 还不在链里，那是正常历史
        # （旧数据），不该报"篡改"。之前没区分，本机真实数据根 8 个旧 run 就把 verify 弄成通红。
        if vc.get("legacy"):
            lines.append("  旧数据：%d 个 run 在封链功能（纪元 %s）之前结束，没有链属正常"
                         % (len(vc.get("legacy") or []), vc.get("epoch") or "?"))
        if vc.get("unsealed"):
            lines.append("  （未封链的是未正常收口的 run，不算篡改）")
        _anc = vc.get("anchors") or {}
        if int(_anc.get("count") or 0) > 0:
            _lat = _anc.get("latest") or {}
            lines.append("  锚点：%d 个｜最新 %s 笔／链尾 %s…%s"
                         % (int(_anc.get("count") or 0), _lat.get("links"),
                            str(_lat.get("tail_hash") or "")[:10],
                            "" if _anc.get("ok") else "  [!!] 锚点与链不一致（链可能被重造）"))
        else:
            lines.append("  锚点：无（建议 `/goal anchor` 打一个并外发，防整条链被重造）")
    except Exception as e:                                       # noqa: BLE001
        lines.append("账本哈希链：校验时出错 %s: %s" % (type(e).__name__, e))
    return "\n".join(lines)
