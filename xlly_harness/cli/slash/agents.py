# -*- coding: utf-8 -*-
"""智能体与语言发现：/agents 系列、/fleet、能力探测与接力。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...ui import C

from .common import (
    _UNHANDLED,
)


def _agents_registry_cmds(R, S, T, parts, sub):
    """agent's lang 名册类：list / add / rm / enable|disable / me / inbox。"""
    if sub in ("", "list", "ls", "组", "名册"):
        st = S.status_payload()
        lines = [f"  我是 {C.BOLD}{st.get('name')}{C.RESET}（{st.get('platform') or '?'}）"
                 f" ｜ 模型 {st.get('model') or '?'} ｜ 架构 {st.get('arch') or '?'}"
                 f" ｜ {'已启用' if st.get('enabled') else '已关闭'}",
                 f"  群口令：{'已配' if _lang_secret() else '未配（不收也不发）'}"
                 f" ｜ {st.get('peers')} 台设备"]
        peers = R.list_peers()
        if not peers:
            lines.append("  " + f"{C.DIM}名册是空的：/agents add phone@192.168.1.7:8765{C.RESET}")
        for p in peers:
            mark = "●" if p.get("enabled", True) else "○"
            try:
                _hs = T._hosts(p)
                _addr = " | ".join("%s:%s" % (h, pt) for h, pt in _hs) if _hs else "(无地址：等它来取)"
            except Exception:                                    # noqa: BLE001
                _addr = ("%s:%s" % (p["host"], p["port"])) if p.get("host") else "(无地址)"
            lines.append("  %s %-10s %s %s" % (mark, p["name"], _addr,
                                               ("｜" + p.get("note")) if p.get("note") else ""))
        inbox = R.read_inbox(5)
        if inbox:
            lines.append(f"  {C.DIM}最近收件箱（{len(inbox)} 条）：{C.RESET}")
            for it in inbox[-5:]:
                lines.append("    - [%s] %s：%s" % (it.get("kind"), it.get("from"),
                                                    str(it.get("text"))[:60]))
        lines.append(f"  {C.DIM}用法：/agents add 名字@IP:端口 ｜ rm 名字 ｜ ping [名字] ｜ "
                     f"ask 名字 你好 ｜ task 名字 把日志总结一下 ｜ caps [名字] ｜ "
                     f"route 任务 --tags a,b ｜ results ｜ role "
                     f"[master|worker] ｜ poll 主IP:8765 ｜ inbox ｜ "
                     f"handoff to 名字 [备注] ｜ resume 名字 [包ID] ｜ "
                     f"lessons sync 名字 [--apply] ｜ discover [--listen]{C.RESET}")
        return "\n".join(lines)

    if sub == "add" and len(parts) >= 2:
        target = parts[1]
        note = parts[2] if len(parts) > 2 else ""
        try:
            if "@" in target or ":" in target:
                d = R.parse_target(target)
                p = R.upsert(d["name"], d["host"], d["port"], note=note)
            else:
                # [主从模式] 只记名字（云主机认识"手机会来取活"，但手机没有固定地址）
                p = R.upsert(target.strip(), "", 0, note=note or "只等它来取（无固定地址）",
                             enabled=False)
        except Exception as e:                                   # noqa: BLE001
            return f"{C.RED}[!!] 加不进去：{e}{C.RESET}"
        if not p.get("host"):
            return (f"{C.GREEN}[ok] 已记名：{p['name']}{C.RESET}（无固定地址，"
                    f"等它自己来取/报活）\n"
                    f"  {C.DIM}适合『手机/U 盘没有固定 IP』的情况：主只记名字，"
                    f"它们用 poll 来领活{C.RESET}")
        return (f"{C.GREEN}[ok] 已加入 agents 组：{p['name']} -> {p['host']}:{p['port']}{C.RESET}\n"
                f"  {C.DIM}默认主从：**只有从机需要被加**；从机不用填主的地址，"
                f"只要两端 [agents] token 一致就行{C.RESET}")

    if sub in ("rm", "remove", "del") and len(parts) >= 2:
        ok = R.remove(parts[1])
        return (f"{C.GREEN}[ok] 已移出：{parts[1]}{C.RESET}" if ok
                else f"{C.YELLOW}[..] 名册里没有：{parts[1]}{C.RESET}")

    if sub in ("enable", "disable") and len(parts) >= 2:
        on = sub == "enable"
        ok = R.enable(parts[1], on)
        return (f"{C.GREEN}[ok] {parts[1]} 已{'启用' if on else '停用'}{C.RESET}" if ok
                else f"{C.YELLOW}[..] 名册里没有：{parts[1]}{C.RESET}")

    if sub in ("me", "self"):
        return (f"  本机名字：{R.self_name()}\n"
                f"  {C.DIM}改名：/settings 里改「agent's lang -> 本机名字」"
                f"（config.toml 的 [agents] self_name）{C.RESET}")

    if sub == "inbox":
        n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
        items = R.read_inbox(n)
        if not items:
            return f"{C.DIM}  收件箱是空的{C.RESET}"
        return "\n".join("  [%s] %s：%s" % (it.get("kind"), it.get("from"),
                                           str(it.get("text"))[:80]) for it in items)
    return _UNHANDLED


def _agents_probe_cmds(R, S, T, parts, sub):
    """agent's lang 探活/委派类：role / results / ping / ask / task。"""
    if sub in ("role", "角色"):
        from ... import config_loader as _CL
        if len(parts) < 2:
            return (f"  本机角色：{C.BOLD}{S.role()}{C.RESET}"
                    f"（master=主：名册里加设备就能用 ｜ worker=从：不用配）\n"
                    f"  {C.DIM}切换：/agents role worker ｜ /agents role master{C.RESET}")
        want = parts[1].strip().lower()
        if want not in ("master", "worker"):
            return f"{C.YELLOW}[..] 只能是 master 或 worker{C.RESET}"
        try:
            _CL.set_value("agents", "role", want)
            from ... import config as _C
            _C.AGENTS_LANG_ROLE = want
        except Exception as e:                                   # noqa: BLE001
            return f"{C.RED}[!!] 写配置失败：{e}{C.RESET}"
        return (f"{C.GREEN}[ok] 本机角色 = {want}{C.RESET}"
                + ("　（主：/agents add 加设备就能用）" if want == "master"
                   else "　（从：token 一致，主连着就能用）"))

    if sub in ("results", "outbox", "队列"):
        items = R.list_outbox(limit=10)
        if not items:
            return f"{C.DIM}  队列是空的（pull 模式下主排的活会列在这里）{C.RESET}"
        out = []
        for it in items:
            mark = {"pending": "待取", "delivered": "已取", "done": "完成",
                    "error": "出错"}.get(str(it.get("status")), str(it.get("status")))
            out.append("  [%s] %s -> %s：%s" % (mark, it.get("ts"), it.get("to"),
                                                str(it.get("text"))[:46]))
            if it.get("result"):
                out.append("        结果：%s" % str(it["result"])[:120])
        return "\n".join(out)

    if sub == "ping":
        targets = ([R.get(parts[1])] if len(parts) > 1 and R.get(parts[1])
                   else [p for p in R.list_peers(include_disabled=False)])
        if not targets:
            return f"{C.YELLOW}[..] 名册里没有可探的设备{C.RESET}"
        out = []
        for p in targets:
            r = T.hello(p, timeout=6)
            if r.get("ok"):
                i = r.get("info") or {}
                out.append(f"  {C.GREEN}[在线]{C.RESET} {p['name']:<10} {i.get('platform')}/"
                           f"{i.get('model')} ｜ 名册 {i.get('enabled')}")
            else:
                out.append(f"  {C.RED}[离线]{C.RESET} {p['name']:<10} {r.get('error')}")
        return "\n".join(out)

    if sub == "ask" and len(parts) >= 3:
        p = R.get(parts[1])
        if not p:
            return f"{C.YELLOW}[..] 名册里没有：{parts[1]}{C.RESET}"
        r = T.ask(p, kind="status", text=parts[2], timeout=30)
        if not r.get("ok"):
            return f"{C.RED}[!!] {r.get('error')}{C.RESET}"
        return f"  【{p['name']}】{(r.get('reply') or {}).get('text')}"

    if sub == "task" and len(parts) >= 3:
        p = R.get(parts[1])
        if not p:
            return f"{C.YELLOW}[..] 名册里没有：{parts[1]}{C.RESET}"
        print(f"{C.DIM}把活委托给 {p['name']}（等它跑完）…{C.RESET}")
        r = T.delegate(p, parts[2])
        if not r.get("ok"):
            return f"{C.RED}[!!] {r.get('error')}{C.RESET}"
        reply = r.get("reply") or {}
        extra = reply.get("extra") or {}
        head = (f"{C.YELLOW}[已接手，还没跑完]{C.RESET}" if extra.get("accepted")
                else f"{C.GREEN}[ok]{C.RESET}")
        return f"  {head} 【{p['name']}】（耗时 {extra.get('seconds', '?')}s）\n" \
               f"{str(reply.get('text') or '')[:2000]}"
    return _UNHANDLED


def _agents_fleet_cmds(R, S, T, parts, sub):
    """agent's lang 能力/派活建议：caps / route。"""
    if sub in ("caps", "cap", "能力"):
        # [2026-10-17 新增·v2 M2] 看某台（或全组）的能力清单
        from ...agents_lang import caps as _Caps
        from ... import config as _C
        try:
            to = float(getattr(_C, "AGENTS_LANG_FLEET_TIMEOUT", 3) or 3)
        except (TypeError, ValueError):
            to = 3.0
        want = parts[1].strip() if len(parts) > 1 else ""
        if want:
            p = R.get(want)
            if not p:
                return f"{C.YELLOW}[..] 名册里没有：{want}{C.RESET}"
            r = _Caps.probe(p, timeout=to)
            if not r.get("ok"):
                return f"{C.RED}[!!] 取 {p['name']} 的能力失败：{r.get('error')}{C.RESET}"
            if not r.get("caps"):
                return (f"{C.YELLOW}[..] {p['name']} 在线，但它的版本还不带能力清单"
                        f"（两端都升到 v2 M2 后就有）{C.RESET}")
            out = [f"  【{p['name']} 的能力】", _fmt_caps_cli(p["name"], r["caps"])]
            w = _Caps.drift(r["caps"])
            if w:
                out.append(f"  {C.YELLOW}！{w}{C.RESET}")
            if r.get("stored"):
                out.append(f"  {C.DIM}（已进本机缓存 {int(_Caps.CACHE_TTL)} 秒）{C.RESET}")
            return "\n".join(out)
        peers = [p for p in R.list_peers(include_disabled=False) if not R.is_self(p)]
        if not peers:
            return f"{C.DIM}  名册里没有别的设备{C.RESET}"
        out = [f"  我 {R.self_name()} ｜ 全组能力（{len(peers)} 台）："]
        for p in peers:
            caps = _Caps.cached(p["name"])
            if not caps:
                r = _Caps.probe(p, timeout=to)
                if r.get("error"):
                    out.append(f"  {C.RED}[取不到]{C.RESET} {p['name']}：{r.get('error')}")
                    continue
                if not r.get("caps"):
                    out.append(f"  {C.YELLOW}[旧版本]{C.RESET} {p['name']}：还不带能力清单")
                    continue
                caps = r["caps"]
            out.append(_fmt_caps_cli(p["name"], caps))
            w = _Caps.drift(caps)
            if w:
                out.append(f"    {C.YELLOW}！{w}{C.RESET}")
        return "\n".join(out)

    if sub in ("route", "派活", "建议", "路由"):
        # [2026-10-17 新增·v2 M2] 按标签给派活建议（**建议不是命令**）
        from ...agents_lang import caps as _Caps
        raw = " ".join(parts[1:]).strip()
        tags = ""
        if "--tags" in raw:
            head_, _, tail_ = raw.partition("--tags")
            raw = head_.strip()
            tags = (tail_.strip().split() or [""])[0]
        need = [t.strip() for t in tags.replace("，", ",").split(",") if t.strip()]
        r = _Caps.route(need_tags=need, timeout=None)
        ranked = r.get("ranked") or []
        if not ranked:
            return f"{C.DIM}  名册里没有别的设备{C.RESET}"
        out = ["  派活建议（任务：%s%s）：" % (raw or "?", ("；要 " + ",".join(need)) if need else "")]
        n = 0
        for it in ranked:
            if it.get("score") is None:
                out.append(f"  {C.DIM}[不推荐] {it['name']} —— "
                           f"{'；'.join(it.get('reasons') or [])}{C.RESET}")
            else:
                n += 1
                out.append("  %d. %s（评分 %s）：%s" % (n, it["name"], it["score"],
                                                       "；".join(it.get("reasons") or [])))
            w = (r.get("drift") or {}).get(it["name"])
            if w:
                out.append(f"      {C.YELLOW}！{w}{C.RESET}")
        for e in (r.get("errors") or []):
            out.append(f"  {C.DIM}（{e.get('name')} 探活失败：{e.get('error')}）{C.RESET}")
        top = next((it for it in ranked if it.get("score") is not None), None)
        if top:
            out.append(f"  {C.DIM}→ 真要派活：/agents task {top['name']} 任务描述{C.RESET}")
        return "\n".join(out)
    return _UNHANDLED


def _agents_handoff_cmd(R, S, T, parts, sub):
    """`/agents handoff to 名字 [备注]`：打包当前会话投递给对端。"""
    if sub not in ("handoff", "接力", "交接"):
        return _UNHANDLED
    # [2026-10-17 新增·v2 M5 协作状态与续用] /agents handoff to <名字> [备注]
    # 口径：打包**当前会话**最近 ≤40 条，投递给对端（存成对端的独立分支）。
    # 本机会话不动；对端也绝不覆盖它自己的会话——要接得在对面显式 resume。
    from ...agents_lang import handoff as _hd
    from ...state import STATE as _ST
    from ...storage import sessions as _ss
    rest = list(parts[1:])
    if rest and rest[0].lower() in ("to", "给", "到"):
        rest = rest[1:]
    if not rest:
        return f"{C.YELLOW}[..] 用法：/agents handoff to 名字 [备注]{C.RESET}"
    p = R.get(rest[0])
    if not p:
        return f"{C.YELLOW}[..] 名册里没有：{rest[0]}{C.RESET}"
    note = " ".join(rest[1:]).strip()
    ws = _ST.get("workspace") or "default"
    sn = _ST.get("session") or "default"
    try:
        hist = _ss.load(workspace=ws, session=sn) or []
    except Exception as _e:                                  # noqa: BLE001
        return f"{C.RED}[!!] 读当前会话失败：{_e}{C.RESET}"
    msgs = []
    for m in hist:
        role = str(m.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        c = str(m.get("content") or "").strip()
        if not c:
            continue
        msgs.append({"role": role, "content": c[:_hd.LIMITS["msg_chars"]]})
    msgs = msgs[-int(_hd.LIMITS["messages"]):]
    if not msgs:
        return f"{C.YELLOW}[..] 当前会话没有可打包的对话（先聊两句再接力）{C.RESET}"
    last_a = next((m["content"] for m in reversed(msgs) if m["role"] == "assistant"), "")
    summary = (note or last_a or msgs[0]["content"])[:int(_hd.LIMITS["summary_chars"])]
    pkg = _hd.build(summary=summary, messages=msgs, origin=R.self_name(), note=note)
    # 字节上限：从最旧的开始丢，直到过校验（不截断摘要、不改单条——超限宁可少带）
    okv, why = _hd.validate(pkg)
    while not okv and len(pkg.get("messages") or []) > 1:
        pkg["messages"] = pkg["messages"][1:]
        okv, why = _hd.validate(pkg)
    if not okv:
        return f"{C.RED}[!!] 打包失败：{why}{C.RESET}"
    print(f"{C.DIM}把 {len(pkg['messages'])} 条对话打包发给 {p['name']}…{C.RESET}")
    r = T.send_handoff(p, pkg)
    if not r.get("ok"):
        return f"{C.RED}[!!] 发送失败：{r.get('error')}{C.RESET}"
    extra = ((r.get("reply") or {}).get("extra") or {})
    st_ = str(extra.get("handoff_status") or "")
    if st_ == "stored":
        return (f"  {C.GREEN}[ok]{C.RESET} 接力包 {pkg['id']} 已存到 {p['name']}"
                f"（留 {extra.get('kept', '?')} 份）\n"
                f"  {C.DIM}在对端说 /agents resume {R.self_name()} 可接入它当前会话{C.RESET}")
    if st_ == "refused":
        return f"{C.YELLOW}[..] {p['name']} 拒收：{extra.get('error')}{C.RESET}"
    return (f"{C.RED}[!!] {p['name']} 回：{st_ or '未知状态'} "
            f"{extra.get('error') or ''}{C.RESET}")


def _agents_resume_cmd(R, S, T, parts, sub):
    """`/agents resume 名字 [包ID]`：列接力包预览 / 接入当前会话。"""
    if sub not in ("resume", "接续"):
        return _UNHANDLED
    # [2026-10-17 新增·v2 M5] /agents resume <名字> [包ID]
    # 不带包ID = 只列预览（防误接）；给了包ID才真正接进**当前**会话
    # （追加不是覆盖；接进来的内容带「接力自 …」前缀标注，来历可查）。
    from ...state import STATE as _ST
    from ...storage import sessions as _ss
    if len(parts) < 2:
        return (f"{C.YELLOW}[..] 用法：/agents resume 名字 [包ID]{C.RESET}\n"
                f"  {C.DIM}不带包ID只列预览；给了包ID才接入当前会话{C.RESET}")
    name = parts[1]
    rows = R.list_handoffs(name)
    if not rows:
        return f"{C.DIM}  {name} 没存过接力包{C.RESET}"
    if len(parts) < 3:
        out = [f"  【{name} 存过的接力包（新的在前）】"]
        for it in rows:
            out.append("  - %s ｜ %s ｜ %s 条 ｜ %s" % (
                it.get("id"),
                str(it.get("created") or it.get("accepted_ts") or "")[:19],
                it.get("messages"), str(it.get("summary") or "")[:80]))
        out.append(f"  {C.DIM}接入：/agents resume {name} 包ID{C.RESET}")
        return "\n".join(out)
    hid = parts[2]
    pkg = R.get_handoff(name, hid)
    if not pkg:
        return (f"{C.YELLOW}[..] 没有这个接力包：{hid}"
                f"（/agents resume {name} 看列表）{C.RESET}")
    ws = _ST.get("workspace") or "default"
    sn = _ST.get("session") or "default"
    try:
        hist = _ss.load(workspace=ws, session=sn) or []
    except Exception as _e:                                  # noqa: BLE001
        return f"{C.RED}[!!] 读当前会话失败：{_e}{C.RESET}"
    add = [m for m in (pkg.get("messages") or []) if isinstance(m, dict)]
    if not add:
        return f"{C.YELLOW}[..] 这个接力包没有对话内容{C.RESET}"
    mark = ("【接力自 %s 的包 %s，%s】%s" % (
        pkg.get("origin") or name, hid, str(pkg.get("created") or "")[:19],
        str(pkg.get("summary") or ""))).strip()
    hist = list(hist) + [{"role": "user", "content": mark}] + add
    okv, why = _ss.save(hist, workspace=ws, session=sn)
    if not okv:
        return f"{C.RED}[!!] 接入失败（没写盘，别当已接）：{why}{C.RESET}"
    tasks = pkg.get("open_tasks") or []
    tail = ("；包里有 %d 个未结事项（/agents resume %s %s 可重看）"
            % (len(tasks), name, hid)) if tasks else ""
    return (f"  {C.GREEN}[ok]{C.RESET} 已把 {name} 的接力包 {hid} 接入当前会话"
            f"（+{len(add)} 条{tail}）")


def _agents_lessons_cmd(R, S, T, parts, sub):
    """`/agents lessons sync 名字 [--apply]`：两段式经验同步。"""
    if sub not in ("lessons", "经验", "记忆"):
        return _UNHANDLED
    # [2026-10-17 新增·v2 M5] /agents lessons sync <名字> [--apply]
    # 两段式（设计稿 §5.5.2）：digest → 只取本机没有的 id → 预览合并结果；
    # 不给 --apply 只预览不动盘。合并冲突口径见 handoff.merge_lessons。
    from ...agents_lang import handoff as _hd
    from ...growth import reflector as _rf
    if len(parts) < 3 or parts[1].lower() not in ("sync", "同步", "拉"):
        return (f"{C.YELLOW}[..] 用法：/agents lessons sync 名字 [--apply]{C.RESET}\n"
                f"  {C.DIM}默认只预览；--apply 才动本机经验库（冲突会留档）{C.RESET}")
    # 注意：parts 是按 maxsplit=2 切的，第 3 段里可能还跟着 --apply，要再分一次
    _seg = [x for x in parts[2].split() if x]
    p = R.get(_seg[0] if _seg else "")
    if not p:
        return f"{C.YELLOW}[..] 名册里没有：{_seg[0] if _seg else ''}{C.RESET}"
    apply_ = "--apply" in [x.lower() for x in _seg[1:]]
    dg = T.lessons_digest(p, timeout=30)
    if not dg.get("ok"):
        return (f"{C.YELLOW}[..] {p['name']} 不给看经验清单："
                f"{dg.get('error') or dg}{C.RESET}")
    try:
        _doc = _rf._load() or {}
        local = list(_doc.get("lessons") or [])
    except Exception as _e:                                  # noqa: BLE001
        return f"{C.RED}[!!] 读本机经验库失败：{_e}{C.RESET}"
    have = {str(x.get("id") or "") for x in local}
    remote_ids = [i for i in (str(x) for x in (dg.get("ids") or [])) if i]
    if not remote_ids:
        return f"  {C.GREEN}[ok]{C.RESET} 对端经验库是空的，不用同步"
    # [口径] 取**全部**列出的 id（不只缺的）：同 id 内容不同要靠逐条比对才
    # 发现得了（设计稿 §5.5.2 的冲突留档规则）；单次有 ≤200 条硬上限兜底。
    got = T.lessons_fetch(p, remote_ids[:int(_hd.LIMITS["lessons_once"])], timeout=60)
    if not got.get("ok"):
        return f"{C.RED}[!!] 拉取失败：{got.get('error') or got}{C.RESET}"
    remote = [x for x in (got.get("lessons") or []) if isinstance(x, dict)]
    merged, rep = _hd.merge_lessons(local, remote, p["name"])
    miss = [i for i in remote_ids if i not in have]
    head = (f"  对端共 {dg.get('count')} 条，本机缺 {len(miss)} 条"
            f"（本次取回 {len(remote)}；对端库截断={bool(dg.get('truncated'))}）\n"
            f"  合并预览：新增 {len(rep['added'])}、同 id 不同 {len(rep['renamed'])}"
            f"（改名 <id>-remote-{p['name']} 追加，本机版保留）、完全一致 "
            f"{len(rep['same'])}")
    if not apply_:
        return head + f"\n  {C.DIM}要真合并：/agents lessons sync {p['name']} --apply{C.RESET}"
    _doc["lessons"] = merged
    okv, why = _rf._save(_doc)
    if not okv:
        return f"{C.RED}[!!] 经验库写盘失败（没合并，别当已合）：{why}{C.RESET}"
    # 留对账（设计稿 §5.5.2）：data/_merge-inbox/agents_lang/；写不了只提示不挡合并
    try:
        import os as _os
        import time as _time
        from ... import config as _C
        inbox = _os.path.join(_C.ROOT_DIR, "data", "_merge-inbox", "agents_lang")
        _os.makedirs(inbox, exist_ok=True)
        rec = {"peer": p["name"], "at": _time.time(),
               "count_remote": len(remote), "report": rep}
        _body = __import__("json").dumps(rec, ensure_ascii=False, indent=2)
        _fp = _os.path.join(inbox, "lessons-merge-%s-%s.json" % (
            _time.strftime("%Y%m%d-%H%M%S"), p["name"]))
        try:
            from ...utils import io as _uio
            _write = getattr(_uio, "save_text", None)
        except Exception:                                    # noqa: BLE001
            _write = None
        if callable(_write):
            _write(_fp, _body)
        else:
            with open(_fp, "w", encoding="utf-8") as _f:
                _f.write(_body)
    except Exception as _e:                                  # noqa: BLE001
        head += f"\n  {C.YELLOW}（对账留档没写成：{_e}）{C.RESET}"
    return f"  {C.GREEN}[ok]{C.RESET} 合并完成：\n" + head


def _agents_discover_cmd(R, S, T, parts, sub):
    """`/agents discover [--listen]` 与 `/agents poll 主IP:8765`。"""
    if sub == "poll":
        # 从机轮询（pull 模式）：主连不到我时，我去主那里领活
        target = parts[1] if len(parts) > 1 else ""
        if not target:
            peers = R.list_peers(include_disabled=False)
            target = ("%s:%s" % (peers[0]["host"], peers[0]["port"])) if peers else ""
        if not target:
            return f"{C.YELLOW}[..] 得给主的地址：/agents poll 主IP:8765{C.RESET}"
        print(f"{C.DIM}开始轮询 {target}（Ctrl+C 停）…{C.RESET}")
        import os as _os
        import subprocess
        import sys as _sys
        script = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.dirname(
            _os.path.abspath(__file__))))), "scripts", "xlly_lang_poll.py")
        try:
            subprocess.call([_sys.executable, script, str(target)])
            return f"{C.GREEN}[ok] 轮询结束{C.RESET}"
        except KeyboardInterrupt:
            return f"{C.YELLOW}[..] 已停{C.RESET}"

    if sub in ("discover", "发现"):
        # [2026-10-17 新增·v2 M6 发现与延迟] /agents discover [--listen]
        # 无参数=看发现状态 + 当前自动发现的名单；--listen=前台监听信标（调试用）。
        from ...agents_lang import discovery as _dis
        listen_ = any(str(x).lower() in ("--listen", "-l") for x in parts[1:])
        if listen_:
            print(f"{C.DIM}前台监听 UDP 信标（端口 {_dis.cfg_port()}）… Ctrl+C 停{C.RESET}")
            ent = _dis.Listener()
            ent.start()
            if ent._sock_error:
                ent.stop()
                return f"{C.RED}[!!] 监听起不来：{ent._sock_error}{C.RESET}"
            seen_n = 0
            try:
                import time as _time
                while True:
                    _time.sleep(1)
                    for it in ent.seen[seen_n:]:
                        print("  [发现] %s @ %s:%s（%s）"
                              % (it.get("name"), it.get("ip"), it.get("port"),
                                 it.get("role") or "?"))
                    seen_n = len(ent.seen)
            except KeyboardInterrupt:
                pass
            finally:
                ent.stop()
            return f"{C.GREEN}[ok]{C.RESET} 监听结束（收到 {len(ent.seen)} 条信标）"
        on = _dis.mode() == "broadcast"
        lines = [f"  发现模式：{C.BOLD}{'broadcast（开）' if on else 'off（关）'}{C.RESET}"
                 f" ｜ 端口 {_dis.cfg_port()} ｜ 周期 {_dis.cfg_interval()}s"
                 f" ｜ TTL {int(_dis.cfg_ttl())}s"]
        disc = [p for p in R.list_peers() if p.get("discovered")]
        if disc:
            lines.append("  自动发现（TTL 过期自动清，手填条目永不碰）：")
            for p in disc:
                lines.append("    - %s @ %s:%s（%s）"
                             % (p["name"], p.get("host") or "?", p.get("port"),
                                "已启用" if p.get("enabled", True) else "停用"))
        elif on:
            lines.append(f"  {C.DIM}暂未发现别的设备（同网段设备开 broadcast 后会自动出现）{C.RESET}")
        if not on:
            lines.append(f"  {C.DIM}打开：设置里 [agents] discovery=broadcast"
                         f"（本机名字要能被别人认出）；前台调试：/agents discover --listen{C.RESET}")
        return "\n".join(lines)
    return _UNHANDLED


def _agents_command(arg: str) -> str:
    """`/agents` 的实现：看名册 / 加删设备 / 探活 / 委托干活 / 看收件箱。

    [2026-10-11 新增] agent's lang 的 CLI 面。名册就是这个命令 + 设置里的「agents 组」。
    """
    try:
        from ...agents_lang import registry as R
        from ...agents_lang import service as S
        from ...agents_lang import transport as T
    except Exception as e:                                       # noqa: BLE001
        return f"{C.RED}[!!] agent's lang 不可用：{e}{C.RESET}"
    body = str(arg or "").strip()
    parts = body.split(maxsplit=2)
    sub = (parts[0].lower() if parts else "")

    _lc = _agents_registry_cmds(R, S, T, parts, sub)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _agents_probe_cmds(R, S, T, parts, sub)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _agents_fleet_cmds(R, S, T, parts, sub)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _agents_discover_cmd(R, S, T, parts, sub)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _agents_handoff_cmd(R, S, T, parts, sub)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _agents_resume_cmd(R, S, T, parts, sub)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _agents_lessons_cmd(R, S, T, parts, sub)
    if _lc is not _UNHANDLED:
        return _lc

    return (f"{C.YELLOW}[..] 认不出这个子命令：{sub}{C.RESET}\n"
            f"  可用：list ｜ add 名字@IP:端口 ｜ rm 名字 ｜ enable/disable 名字 ｜ "
            f"ping [名字] ｜ ask 名字 问题 ｜ task 名字 活 ｜ caps [名字] ｜ "
            f"route 任务 [--tags a,b] ｜ inbox [n] ｜ me ｜\n"
            f"  handoff to 名字 [备注] ｜ resume 名字 [包ID] ｜ lessons sync 名字 [--apply] ｜ "
            f"discover [--listen]")


def _fmt_caps_cli(name: str, caps: dict) -> str:
    """把一份 caps 压成一行（CLI 版；缺的字段不编，直接不写）。"""
    if not caps:
        return f"  {C.DIM}- {name}：（没有能力数据）{C.RESET}"
    tools = caps.get("tools") if isinstance(caps.get("tools"), dict) else {}
    sk = caps.get("skills") if isinstance(caps.get("skills"), dict) else {}
    res = caps.get("resources") if isinstance(caps.get("resources"), dict) else {}
    bits = []
    if caps.get("platform"):
        bits.append("platform=%s" % caps.get("platform"))
    if caps.get("arch"):
        bits.append("arch=%s" % caps.get("arch"))
    ver = str(caps.get("version") or "")
    if ver:
        g = str(caps.get("git") or "")
        bits.append("版本=%s%s" % (ver, (" (%s)" % g) if g else ""))
    if tools:
        cnt = tools.get("count")
        bits.append("工具=%s%s" % ("已加载" if tools.get("loaded") else "未加载",
                                   ("×%s" % cnt) if cnt is not None else ""))
        tg = tools.get("tags") or []
        if tg:
            bits.append("标签=%s" % ",".join(map(str, tg)))
    if sk.get("count") is not None:
        bits.append("技能=%s" % sk["count"])
    bits.append(("正忙=%s" % str(caps.get("busy"))[:40]) if caps.get("busy") else "空闲")
    if res.get("battery_pct") is not None:
        bits.append("电量=%s%%%s" % (res.get("battery_pct"),
                                    "（充电中）" if res.get("charging") else ""))
    return "  - %s：%s" % (name, " ｜ ".join(bits))


def _lang_secret() -> str:
    try:
        from ...agents_lang import protocol as P
        return P.secret()
    except Exception:                                            # noqa: BLE001
        return ""


def _fleet_command(arg: str) -> str:
    """`/fleet` 的实现（v2 M3，设计稿 §5.3）：一屏看全队 + 跨设备轨迹合并。

    · `/fleet`                名册各台在线/版本/队列/漂移一屏（只读，不调模型）；
    · `/fleet trace 任务ID [设备]`  本机 delegate span + 远端 trace_fetch 合并成时间线。
    """
    try:
        from ...agents_lang import fleet as F
    except Exception as e:                                       # noqa: BLE001
        return f"{C.RED}[!!] fleet 不可用：{e}{C.RESET}"
    body = str(arg or "").strip()
    parts = body.split(maxsplit=2)
    sub = (parts[0].lower() if parts else "")
    if sub in ("", "list", "ls", "全队", "队"):
        try:
            rep = F.collect()
        except Exception as e:                                   # noqa: BLE001
            return f"{C.RED}[!!] 编队采集失败：{e}{C.RESET}"
        return "\n".join(F.render_lines(rep))
    if sub in ("trace", "轨迹"):
        tid = parts[1] if len(parts) >= 2 else ""
        peer = parts[2].strip() if len(parts) > 2 else ""
        try:
            return "\n".join(F.trace_lines(tid, peer_name=peer))
        except Exception as e:                                   # noqa: BLE001
            return f"{C.RED}[!!] 取轨迹失败：{e}{C.RESET}"
    return (f"{C.YELLOW}[..] 认不出这个子命令：{sub}{C.RESET}\n"
            f"  用法：/fleet ｜ /fleet trace 任务ID [设备名]")
