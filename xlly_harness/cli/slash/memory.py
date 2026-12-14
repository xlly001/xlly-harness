# -*- coding: utf-8 -*-
"""记忆与技能：/lessons /episodes /activity /queue /tasks /self /skills。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...ui import C

from .common import (
    _UNHANDLED,
)


def _slash_self_cmd(op, a1, client):
    """`/self`：自我面板（经验/技能/知识库/情节/备份/队列/预算体检）。"""
    if op != "/self":
        return _UNHANDLED
    d = client.self_panel()
    if a1 in ("--json", "-j"):
        import json as _j
        print(_j.dumps(d, ensure_ascii=False, indent=2)[:2000])
    else:
        # [2026-09-29 修复] 原来这里解包给 C 赋值，会让整个 _slash 函数
        # 把 C 判成局部变量，导致前面所有 C.xxx 抛 UnboundLocalError
        # （即所有 / 命令一执行就崩）。改用 _CYN，C 回归全局颜色模块。
        _CYN, G, Y, D, R, B = ("\033[36m", "\033[32m", "\033[33m",
                               "\033[2m", "\033[0m", "\033[1m")
        print(f"{B}{_CYN}自我面板{R}  v{d.get('version','?')}"
              f"  {D}会话 {d.get('session','?')}{R}")
        les = d.get("lessons") or {}
        sk = d.get("skills") or []
        eps = d.get("episodes") or []
        print(f"  经验 {G}{les.get('total',0)}{R} 条"
              f"   技能 {G}{len(sk)}{R} 个"
              f"   知识库 {G}{d.get('rag_docs',0)}{R} 篇"
              f"   情节 {G}{len(eps)}{R} 条"
              f"   备份 {G}{d.get('backups',0)}{R} 份")
        q = d.get("queue") or {}
        print(f"  队列 待办 {Y}{q.get('pending',0)}{R}"
              f"  运行 {Y}{q.get('running',0)}{R}"
              f"  完成 {G}{q.get('done',0)}{R}")
        recent = les.get("recent") or []
        if recent:
            print(f"  {D}最近经验：{R}")
            for it in recent[:3]:
                s = it.get("summary", it) if isinstance(it, dict) else it
                print(f"    - {str(s)[:70]}")
        if eps:
            print(f"  {D}最近情节：{R}")
            for it in eps[:3]:
                s = it.get("summary", it) if isinstance(it, dict) else it
                print(f"    - {str(s)[:70]}")
        # [2026-10-22 新增] 预算体检：单步闸必须小于全局熔断，否则
        # 单步闸永远不先触发（见 goal_mode/policy.py 顶部第 1 条）。
        try:
            from ...goal_mode import policy as _pol2
            _issues = _pol2.validate_budget()
            for _it in _issues:
                print(f"  {Y}[预算] {_it}{R}")
        except Exception:                            # noqa: BLE001
            pass
        print(f"  {D}看原始 JSON：/self --json{R}")
    return None


def _slash_skills_cmd(op, a1, a2):
    """`/skills`：技能库的列表 / 查看 / 删除 / 真跑。"""
    if op != "/skills":
        return _UNHANDLED
    # [2026-10-22 补齐] /self 里只有「技能库 N 条 + 最近 3 条」，没有任何
    # 查看/删除入口。后端 growth.skills 早就齐了，这里补上。
    _CYN, G, Y, D, R, B = ("\033[36m", "\033[32m", "\033[33m",
                           "\033[2m", "\033[0m", "\033[1m")
    from ...growth import skills as _sk
    _sub = (a1 or "list").lower()
    if _sub in ("", "list", "ls"):
        _rows = _sk.list_skills()
        print(f"{B}{_CYN}技能库{R}  {len(_rows)} 条  "
              f"{D}/skills view <名字> 看正文 · /skills del <名字> 删除{R}")
        for _s in _rows:
            _tags = ",".join(_s.get("tags") or [])[:26]
            print("  %-20s %-7s 用过%-3s %s"
                  % (str(_s.get("name"))[:20], str(_s.get("status") or "")[:7],
                     _s.get("uses", 0), D + _tags + R))
    elif _sub == "view":
        _hits = _sk.find_skills(a2 or "")
        if not _hits:
            print(f"{Y}没找到技能：{a2}{R}")
        for _s in _hits[:3]:
            print(f"{B}{_s.get('name')}{R} {D}v{_s.get('version')} "
                  f"用过 {_s.get('uses', 0)} 次{R}")
            print(str(_s.get("body") or "(无正文)")[:1200])
    elif _sub in ("del", "rm", "delete"):
        _ok = _sk.remove_skill(a2 or "")
        print(f"{G if _ok else Y}{'已删除' if _ok else '没找到'}: {a2}{R}")
    elif _sub == "run":
        # [2026-10-22] 原先是「请你自己去说跑技能」的提示——那是没补齐。
        # 这里真跑：复刻 skill_run 工具内部（build_skill_prompt + run_one
        # + bump_use），但不走工具层，免得在命令行里弹权限闸门。
        _bits = (a2 or "").split(maxsplit=1)
        _nm = _bits[0] if _bits else ""
        _inp = _bits[1] if len(_bits) > 1 else ""
        if not _nm:
            print(f"{D}用法：/skills run <名字> [输入] · 加 --dry 只预览{R}")
        else:
            _dry = "--dry" in _inp
            _inp = _inp.replace("--dry", "").strip()
            from ...skills.runner import build_skill_prompt
            _pop, _err = build_skill_prompt(_nm, _inp)
            if _err:
                print(f"{Y}跑不了：{_err}{R}")
            elif _dry:
                print(f"{B}{_CYN}技能 prompt 预览{R}  {_nm}")
                print(str(_pop)[:1500])
            else:
                print(f"{D}正在用子 agent 执行技能 {_nm}…（可能要几十秒）{R}")
                from ...agents.orchestrator import run_one
                from ...skills.store import bump_use
                try:
                    _, _res = run_one({"task": _pop, "role": "general",
                                       "id": "skill-%s" % _nm})
                    _ok2 = not str(_res).lstrip().startswith(
                        ("[错误]", "[API 错误]"))
                    bump_use(_nm, ok=_ok2)
                    print(str(_res)[:2000])
                    print(f"{G if _ok2 else Y}—— 技能 {_nm} "
                          f"{'执行成功' if _ok2 else '执行失败'}{R}")
                except Exception as _ex:
                    bump_use(_nm, ok=False)
                    print(f"{R}执行异常：{type(_ex).__name__}: "
                          f"{str(_ex)[:200]}{R}")
    else:
        print(f"{D}用法：/skills [list | view 名字 | del 名字 | run 名字]{R}")
    return None


def _slash_memory_cmds(op, a1, a2, client):
    """`/lessons`、`/episodes`、`/activity`、`/queue`、`/tasks`。"""
    # [2026-10-29 修·真缺陷] 原来 `D/R/G/Y/B` 只在本函数的 `/lessons`、
    # `/episodes`、`/activity` 三个分支里各自赋值；Python 会把它们当作**整个函数**
    # 的局部变量。于是 `/tasks` 单独执行时 `D`/`R` 未绑定 ->
    # `UnboundLocalError: cannot access local variable 'D'`，命令永久不可用
    # （除非同一进程里先跑过 /activity）。别名统一提到函数顶部，分支内不再重复定义。
    _CYN, G, Y, D, R, B = ("\033[36m", "\033[32m", "\033[33m",
                           "\033[2m", "\033[0m", "\033[1m")
    if op == "/lessons":
        # [2026-10-22 补齐] 经验库同理：原来只能在 /self 里瞥见最近 3 条。
        from ...growth import reflector as _rf
        _sub = (a1 or "list").lower()
        if _sub in ("", "list", "ls"):
            _rows = _rf.list_lessons(limit=40)
            print(f"{B}{_CYN}经验库{R}  {len(_rows)} 条  "
                  f"{D}/lessons del <id> 删除{R}")
            for _l in _rows:
                print("  %-14s %-9s w=%-4s %s"
                      % (str(_l.get("id"))[:14], str(_l.get("kind"))[:9],
                         _l.get("weight", 0), str(_l.get("summary"))[:64]))
        elif _sub in ("del", "rm", "delete"):
            _ok = _rf.remove_lesson(a2 or "")
            print(f"{G if _ok else Y}{'已删除' if _ok else '没找到'}: {a2}{R}")
        else:
            print(f"{D}用法：/lessons [list | del id]{R}")
        return None
    if op == "/episodes":
        # [2026-10-22 补齐] 情节记忆：/self 只看当前会话最近 3 条，不能搜。
        from ...memory import episodic as _ep
        _sub = (a1 or "recent").lower()
        _ep.init()
        if _sub in ("", "recent", "ls"):
            _rows = _ep.recent(limit=10)
            print(f"{B}{_CYN}情节记忆{R}  最近 {len(_rows)} 条  "
                  f"{D}/episodes search <词> 搜索{R}")
            for _r in _rows:
                _oneline = lambda x: " ".join(str(x).split())
                if isinstance(_r, (list, tuple)) and len(_r) >= 2:
                    print("  [%s] %s" % (_r[1], _oneline(_r[0])[:72]))
                else:
                    print("  %s" % _oneline(_r)[:72])
        else:
            _q = a2 or a1
            _rows = _ep.recall(_q, limit=8)
            print(f"{B}{_CYN}情节搜索{R}  {_q}  命中 {len(_rows)} 条")
            for _r in _rows:
                # recall 返回 (score, id, scope, summary)：摘要在第 4 位，
                # 原写法取 _r[0] 打出来是一串分数（2026-10-22 实测发现）
                _oneline = lambda x: " ".join(str(x).split())
                if isinstance(_r, (list, tuple)) and len(_r) >= 4:
                    print("  %-6.2f %s" % (float(_r[0]), _oneline(_r[3])[:76]))
                elif isinstance(_r, (list, tuple)):
                    print("  %s" % _oneline(_r[-1])[:80])
                else:
                    print("  %s" % _oneline(_r)[:80])
        return None
    if op == "/activity":
        # [2026-10-22 补齐] 活动流：后端 /v1/activity 一直有，CLI 里查不到。
        if client is None:
            print(f"{Y}/activity 需要连上服务端才能查{R}")
            return None
        _d = client.activity() or {}
        _items = _d.get("items") or _d.get("events") or []
        print(f"{B}{_CYN}活动流{R}  {len(_items)} 条  {D}latest={_d.get('latest', 0)}{R}")
        for _e in _items[-15:]:
            if isinstance(_e, dict):
                _k = _e.get("kind") or _e.get("type") or _e.get("name") or ""
                _t = _e.get("text") or _e.get("detail") or _e.get("message") or _e
                print("  %-10s %s" % (str(_k)[:10], str(_t)[:70]))
            else:
                print("  %s" % str(_e)[:70])
        if not _items:
            print(f"  {D}(暂无活动){R}")
        return None
    if op == "/queue":
        for t in client.queue().get("tasks", []):
            print(f"  [{t['id']}] ({t['status']}) {t['task'][:60]}")
        return None
    if op == "/tasks":
        # [2026-10-20] HELP 里一直有 /tasks，但行式 CLI 从来没有实现（wui 有）。
        # 敲下去会落到「未知命令」，而 TUI 侧栏其实一直在读同一个接口。
        r = client.tasks() or {}
        items = r.get("tasks") or []
        if not items:
            print(f"  {D}（当前会话没有待办）{R}")
        for t in items:
            if not isinstance(t, dict):
                print(f"  - {str(t)[:70]}")
                continue
            done = bool(t.get("done"))
            mark = f"{C.GREEN}✓{C.RESET}" if done else f"{D}·{C.RESET}"
            tid = str(t.get("id") or "")
            body = str(t.get("text") or t.get("task") or t.get("title") or "")
            print(f"  {mark} {D}{tid:<4}{R} {body[:70]}")
        if r.get("summary"):
            print(f"  {D}{r['summary']}{R}")
        return None
    return _UNHANDLED
