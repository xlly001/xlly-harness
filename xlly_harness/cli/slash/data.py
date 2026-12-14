# -*- coding: utf-8 -*-
"""数据与扩展：/rag /task* /vault /knowledge /ckg /plugin /batch。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...ui import C

from .common import (
    _UNHANDLED,
    _dispatch_new,
)


def _slash_misc_cmds(op, a1, a2):
    """`/knowledge`、`/ckg`、`/plugin`、`/batch` 四个杂项命令。"""
    if op == "/knowledge":
        # [2026-10-16 新增] agent 常识库：**基本不会变**的稳定事实（编码/行尾、路径与数据根、
        # 原子写与"失败必须说出口"、子进程引号、git 嵌套仓库、便携 Python、跨平台差异、工具选择）。
        # 与 agent 侧的 `common_knowledge` 工具**同源**（都读 xlly_harness/knowledge/common.py），
        # 口径只有一份；也**不注入每轮提示词**（性能优先）。
        from ...knowledge import common as _K
        _q = (a1 or "").strip()
        # 先当 id 试（`/knowledge enc.bat-gbk-crlf`）——**精确取一条**，省得翻搜索结果
        _one = _K.get(_q) if _q else None
        if _one:
            print(f"{C.CYAN}[{_one['topic']}]{C.RESET} {C.DIM}{_one['id']}{C.RESET}")
            print("  " + _one["text"])
            return None
        if _q.lower() in ("all", "全部", "所有", "-a"):
            print(f"{C.DIM}agent 常识库 全 {len(_K.FACTS)} 条：{C.RESET}")
            for _f in _K.all_facts():
                print(f"{C.CYAN}[{_f['topic']}]{C.RESET} {C.DIM}{_f['id']}{C.RESET}")
                print("  " + _f["text"])
            return None
        for _ln in _K.render(_q or None):
            print(_ln)
        return None
    if op == "/ckg":
        # [0.28] 项目代码本地向量检索：/ckg build|query|clear|status
        _dispatch_new("ckg_cmds", a1, a2)
        return None
    if op == "/plugin":
        # [0.28] 插件启停（/plugins 是旧的扁平命令，保留兼容）
        _dispatch_new("plugin_cmds", a1, a2)
        return None
    if op == "/batch":
        # [0.28] 批量任务脚本：/batch run|list|show
        _dispatch_new("batch_cmds", a1, a2)
        return None
    return _UNHANDLED


def _slash_data_cmds(op, a1, a2, client):
    """`/rag`、`/task`、`/save-task|load-task|list-task`、`/vault`。"""
    if op == "/rag":
        if a1 == "list":
            for d in client.rag_docs().get("docs", []):
                print(f"  {d['path']}  ({d['chunks']} 块)")
        elif a1 == "search" and a2:
            for x in client.rag_search(a2).get("results", []):
                print(f"  [{x['score']:.2f}] {x['path']} #{x['idx']}")
        else:
            print("[!!] 用法: /rag list | /rag search <词>")
        return None
    if op == "/task":
        # [0.28] 任务断点：/task save|load|list|rm
        _dispatch_new("task_cmds", a1, a2)
        return None
    if op in ("/save-task", "/load-task", "/list-task"):
        # [0.28] 需求里给的短横线形式（save-task / load-task / list-task），
        # 等价于 /task save|load|list；裸词写法由 normalize_command 归一到这里。
        _dispatch_new("task_cmds",
                      op.lstrip("/").replace("-task", ""),
                      (a1 + " " + a2).strip())
        return None
    if op == "/vault":
        # [2026-10-16 新增·接上断链] 保险库：status / unlock / save。
        # 解锁**必须在服务端进程里**做（跑 agent 的是服务端；CLI 只是客户端），
        # 所以这里只负责输密码 + 转发。由来见 server/routes_vault.py 顶部注释。
        _sub = (a1 or "").strip().lower()
        from ... import vault as _vault
        if client is None:
            print(f"{C.YELLOW}没有连到后端：保险库的解锁/落盘都在服务端进程里做，"
                  f"先起后端再试{C.RESET}")
            return None
        if _sub in ("", "status", "状态"):
            _r = client.vault_status()
            if not isinstance(_r, dict) or _r.get("error"):
                print(f"{C.RED}[!!] 读取失败：{( _r or {}).get('error')}{C.RESET}")
                return None
            print("%s保险库%s：开关 %s ｜ 密文 %s ｜ 本进程 %s"
                  % (C.GREEN, C.RESET,
                     "开" if _r.get("enabled") else "关",
                     "有" if _r.get("exists") else "没有",
                     "已解锁" if _r.get("unlocked") else "未解锁"))
            if _r.get("applied"):
                print(f"{C.DIM}  已生效：{'、'.join(_r['applied'])}{C.RESET}")
            if not _r.get("exists"):
                print(f"{C.DIM}  还没有密文：`/vault save` 会把当前配置里的 "
                      f"api_key / base_url 加密存起来{C.RESET}")
            return None
        if _sub in ("unlock", "解锁"):
            _pw = _vault.prompt_password()
            if not _pw:
                print(f"{C.DIM}已取消{C.RESET}")
                return None
            _r = client.vault_unlock(_pw)
            if isinstance(_r, dict) and _r.get("ok"):
                _ap = _r.get("applied") or []
                print(f"{C.GREEN}[ok] 已解锁{C.RESET}"
                      + (f"（生效：{'、'.join(_ap)}）" if _ap else ""))
            else:
                print(f"{C.RED}[!!] {(_r or {}).get('error') or '解锁失败'}{C.RESET}")
            return None
        if _sub in ("save", "存", "保存"):
            _pw = _vault.prompt_password(confirm=True)
            if not _pw:
                print(f"{C.DIM}已取消{C.RESET}")
                return None
            _r = client.vault_save(_pw)
            if isinstance(_r, dict) and _r.get("ok"):
                print(f"{C.GREEN}[ok] 已加密落盘{C.RESET}"
                      f"（{'、'.join(_r.get('saved') or [])}）")
            else:
                print(f"{C.RED}[!!] {(_r or {}).get('error') or '落盘失败'}{C.RESET}")
            return None
        print(f"{C.YELLOW}[!!] 用法：/vault status ｜ /vault unlock ｜ "
              f"/vault save{C.RESET}")
        return None
    return _UNHANDLED
