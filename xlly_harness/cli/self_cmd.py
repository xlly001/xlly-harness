"""自我面板：把成长、记忆、知识库、队列汇总一页。"""

import os
from ..ui import C
from . import logo  # [2026-10-22] 分隔线跟随终端宽
from .. import config


def _bar():
    # [2026-10-22] 原来写死 44 列，宽终端里只画半行。
    return logo.divider()


def show():
    from .. import __version__
    print()
    print(f"{C.BOLD}XLLY 自我面板{C.RESET}  {C.DIM}v{__version__}{C.RESET}")
    print(_bar())

    # 经验
    try:
        from ..growth import reflector
        lessons = reflector.list_lessons(limit=5)
        total = len(reflector._load()["lessons"])
        print(f"{C.YELLOW}经验库{C.RESET}  {total} 条")
        for l in lessons[-3:]:
            print(f"  [{l['id']}] ({l['kind']}) {l['summary'][:60]}")
    except Exception as e:
        print(f"{C.DIM}经验库不可用：{e}{C.RESET}")

    # 技能
    try:
        from ..growth import skills
        sk = skills.list_skills()
        print(f"\n{C.YELLOW}技能库{C.RESET}  {len(sk)} 条")
        for s in sk[-3:]:
            print(f"  [{s['id']}] {s['name']}（用过 {s.get('uses', 0)} 次）")
    except Exception as e:
        print(f"{C.DIM}技能库不可用：{e}{C.RESET}")

    # 情节记忆
    try:
        from ..memory import episodic
        from ..state import STATE
        episodic.init()
        rows = episodic.recent(scope=STATE["session"], limit=3)
        print(f"\n{C.YELLOW}情节记忆{C.RESET}（当前会话）")
        for summ, imp, _ in rows:
            print(f"  [{imp}] {summ[:60]}")
        if not rows:
            print(f"  {C.DIM}(空){C.RESET}")
    except Exception as e:
        print(f"{C.DIM}情节记忆不可用：{e}{C.RESET}")

    # 知识库
    try:
        from ..memory import rag
        rag.init()
        docs = rag.list_docs()
        print(f"\n{C.YELLOW}知识库{C.RESET}  {len(docs)} 个文档")
        for d in docs[-3:]:
            print(f"  {d[0]}（{d[2]} 块）")
    except Exception as e:
        print(f"{C.DIM}知识库不可用：{e}{C.RESET}")

    # 任务队列
    try:
        from ..growth import queue as q
        tasks = q.list_tasks()
        pending = sum(1 for t in tasks if t["status"] == "pending")
        running = sum(1 for t in tasks if t["status"] == "running")
        done = sum(1 for t in tasks if t["status"] == "done")
        print(f"\n{C.YELLOW}任务队列{C.RESET}  待处理 {pending} / 运行中 {running} / 完成 {done}")
    except Exception as e:
        print(f"{C.DIM}任务队列不可用：{e}{C.RESET}")

    # 本地模型
    try:
        from ..llm import local_fallback
        if local_fallback.ollama_available():
            models = local_fallback.list_local_models()
            print(f"\n{C.YELLOW}本地模型{C.RESET}  Ollama 可用，已装 {len(models)} 个：")
            for m in models[:5]:
                print(f"  - {m}")
        else:
            print(f"\n{C.YELLOW}本地模型{C.RESET}  {C.DIM}Ollama 未运行{C.RESET}")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/self_cmd:84")

    # 备份
    try:
        from .upgrade_cmd import BACKUP_DIR
        n = len(os.listdir(BACKUP_DIR)) if os.path.isdir(BACKUP_DIR) else 0
        print(f"\n{C.YELLOW}备份{C.RESET}  {n} 个")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/self_cmd:92")

    print(_bar())
