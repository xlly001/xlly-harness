# -*- coding: utf-8 -*-
"""CLI 子命令：/ckg —— 项目代码本地向量检索（CKG）。

用法（在 xlly 对话里直接敲）：

  /ckg build [路径] [--name X] [--force]   给目录建/更新本地索引（增量）
  /ckg query <文本> [--top N] [--name X]   按语义检索代码片段
  /ckg clear [--name X]                    删除某个索引（只删索引，不动源码）
  /ckg status [--name X]                   看索引现状（文件数/块数/建库时间）

两个设计取舍，写下来免得被当成 bug 改掉：

1) **总开关关闭时命令照旧可用**。CKG_ENABLED 管的是「要不要自动把命中注入
   上下文」，而 /ckg 的四个动作全是本机读写（不联网、不改源码），
   关着只是不让它自动插手对话，没必要连手动用都不让。关闭时打印一句提示
   告诉用户怎么开。

2) **query 只打印定位信息**（path:start-end 分数 名字），不打印代码正文。
   目的就是「先看命中在哪，再决定读哪个文件」——终端里一屏能看十几条，
   正文交给 ckg_query 工具或 read_file。这样 /ckg query 在几百条命中时也
   不会把终端刷爆。
"""
import time

from .. import config
from ..ckg import build as _build
from ..ckg import clear as _clear
from ..ckg import query as _query, status as _status
from ..ui import C

DEFAULT_NAME = "default"

USAGE = (f"{C.BOLD}/ckg{C.RESET} 项目代码本地向量检索（源码不出本机）\n"
         f"  {C.GREEN}/ckg build [路径] [--name X] [--force]{C.RESET}"
         f"   建/更新本地索引（增量，只处理改过的文件）\n"
         f"  {C.GREEN}/ckg query <文本> [--top N] [--name X]{C.RESET}"
         f"   按语义检索代码片段\n"
         f"  {C.GREEN}/ckg clear [--name X]{C.RESET}"
         f"   删除索引（只删可再生的索引数据，不动源码）\n"
         f"  {C.GREEN}/ckg status [--name X]{C.RESET}"
         f"   查看索引现状\n"
         f"{C.DIM}检索是语义的（按意思找），精确找字符串请用 grep；"
         f"索引与查询全程本地嵌入，代码不会上传。{C.RESET}")

# 需要「后面跟一个值」的开关（--name X）；其余开关视为布尔（--force）
_VALUE_FLAGS = {"name", "top", "k", "max", "max-chars", "max_chars", "dir"}


def _parse(rest):
    """把剩余参数切成 (位置参数列表, 开关字典)。

    支持 `--name X` 与 `--name=X` 两种写法（用户两种都会敲）。
    未知开关一律当布尔，这样加新开关时不用改这里，也不会因为
    多打一个 --foo 就把路径当值吃掉。
    """
    toks = (rest or "").split()
    pos, opts = [], {}
    i = 0
    while i < len(toks):
        t = toks[i]
        if t == "-f":
            opts["force"] = "true"
        elif t.startswith("--"):
            key = t[2:]
            val = None
            if "=" in key:
                key, _, val = key.partition("=")
            low = key.strip().lower()
            if val is None and low in _VALUE_FLAGS \
                    and i + 1 < len(toks) and not toks[i + 1].startswith("--"):
                val = toks[i + 1]
                i += 1
            opts[low] = val if val is not None else "true"
        else:
            pos.append(t)
        i += 1
    return pos, opts


def _val(opts, key, default=""):
    """取字符串开关值；`--name` 后面漏了值时会拿到 "true"，视为没给。"""
    v = opts.get(key)
    if v is None or v == "true" or v == "":
        return default
    return v


def _int(opts, keys, default):
    """取整数开关值（支持 --top / --k 两种写法）。坏值回退默认，不报错。"""
    for k in keys:
        v = opts.get(k)
        if v is None or v == "true":
            continue
        try:
            return int(v)
        except (TypeError, ValueError):
            return default
    return default


def _name(opts):
    return _val(opts, "name", DEFAULT_NAME) or DEFAULT_NAME


def _enabled_note():
    """总开关关闭时的提示（命令仍然执行，只是不自动注入）。"""
    if getattr(config, "CKG_ENABLED", False):
        return ""
    return (f"{C.DIM}提示：CKG 总开关当前是关闭的（不会自动把命中注入上下文）。"
            f"要开启请在 config.toml 的 [ckg] 段写 enabled = true。{C.RESET}")


def _stamp(ts):
    """时间戳 -> 本地可读时间。坏值原样显示，不抛。"""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(ts)))
    except (TypeError, ValueError, OSError, OverflowError):
        return str(ts or "?")


def cmd_build(rest):
    """建库：打印扫描/索引/跳过/清理 与耗时。"""
    pos, opts = _parse(rest)
    root = pos[0] if pos else (getattr(config, "CKG_DIR", ".") or ".")
    name = _name(opts)
    force = opts.get("force") == "true"
    print(f"{C.DIM}正在索引 {root}（索引名 {name}"
          f"{'，强制全量' if force else '，增量'}）…{C.RESET}")
    res = _build(root=root, name=name, force=force)
    if not res.get("ok"):
        print(f"{C.RED}建库失败：{res.get('error', '未知原因')}{C.RESET}")
        return
    print(f"{C.GREEN}[ok]{C.RESET} 索引 {res.get('name')} 建库完成"
          f"  {C.DIM}根目录 {res.get('root')}{C.RESET}")
    print(f"  扫描 {res.get('files_scanned', 0)} 个文件；"
          f"本次索引 {res.get('files_indexed', 0)} 个"
          f"（写入 {res.get('chunks_indexed', 0)} 块）；"
          f"跳过未变 {res.get('skipped', 0)} 个；"
          f"清理已删 {res.get('deleted', 0)} 个")
    print(f"  索引总块数 {res.get('chunks', 0)}，耗时 {res.get('elapsed_ms', 0)}ms")
    if res.get("failed"):
        print(f"{C.YELLOW}  失败 {res.get('failed')} 个："
              f"{'；'.join(res.get('errors') or [])}{C.RESET}")
    note = _enabled_note()
    if note:
        print(note)


def cmd_query(rest):
    """检索：每行一条 `path:start-end  分数  名字`。"""
    pos, opts = _parse(rest)
    text = " ".join(pos).strip()
    if not text:
        print(f"{C.RED}要检索什么？用法：/ckg query <文本> [--top N] [--name X]{C.RESET}")
        return
    name = _name(opts)
    top = _int(opts, ("top", "k"), int(getattr(config, "CKG_TOP_K", 5) or 5))
    budget = _int(opts, ("max", "max-chars", "max_chars"),
                  int(getattr(config, "CKG_MAX_CHARS", 800) or 800))
    res = _query(text, name=name, top_k=top, max_chars=budget)
    if res.get("error"):
        print(f"{C.RED}检索失败：{res['error']}{C.RESET}")
        return
    if res.get("note"):
        print(f"{C.YELLOW}{res['note']}{C.RESET}")
        return
    hits = res.get("hits") or []
    if not hits:
        print(f"{C.DIM}没有命中（索引 {res.get('name')}）。"
              f"换个说法，或先 /ckg build 建库。{C.RESET}")
        return
    print(f"{C.DIM}索引 {res.get('name')}，命中 {len(hits)} 段，"
          f"共 {res.get('chars', 0)} 字符{C.RESET}")
    for h in hits:
        print(f"  {C.GREEN}{h.get('key', '')}{C.RESET}  "
              f"{h.get('score', 0.0):.3f}  {h.get('name', '')}")
    note = _enabled_note()
    if note:
        print(note)


def cmd_clear(rest):
    """清索引：无需确认（只删派生的索引数据，源码一个字都不动）。"""
    _pos, opts = _parse(rest)
    name = _name(opts)
    res = _clear(name)
    print(f"{C.GREEN}[ok]{C.RESET} 已清除索引 {res.get('name')}："
          f"向量 {res.get('vectors_removed', 0)} 条，"
          f"清单文件{'已删除' if res.get('manifest_removed') else '本就不存在'}")


def cmd_status(rest):
    """看现状：清单记录块数 vs 库中实际条数（两者不等 = 上次建库没写完）。"""
    _pos, opts = _parse(rest)
    name = _name(opts)
    st = _status(name)
    state = (f"{C.GREEN}已开启{C.RESET}" if st.get("enabled")
             else f"{C.YELLOW}已关闭（手动命令仍可用）{C.RESET}")
    print(f"{C.BOLD}CKG 索引 {st.get('name')}{C.RESET}  总开关：{state}")
    print(f"  索引根  ：{st.get('root') or '（还没有建过库）'}")
    print(f"  文件数  ：{st.get('files', 0)}")
    print(f"  清单块数：{st.get('chunks', 0)}")
    print(f"  库中向量：{st.get('vectors', 0)}")
    if st.get("vectors", 0) not in (-1, st.get("chunks", 0)):
        print(f"{C.YELLOW}  清单与库中条数不一致：上次建库可能中途失败，"
              f"可以 /ckg build --force 全量重建{C.RESET}")
    print(f"  上次建库：{_stamp(st.get('built_at'))}")
    print(f"  清单文件：{st.get('manifest_path')}")
    note = _enabled_note()
    if note:
        print(note)


def handle(a1, a2):
    """CLI 入口：`/ckg <a1> <a2>`（commands.py 按 maxsplit=2 切分后传入）。

    与 cli/models_cmd.py 的约定保持一致：只打印，不返回值。
    """
    op = (a1 or "").strip().lower()
    rest = (a2 or "").strip()
    if op in ("", "help", "?"):
        print(USAGE)
    elif op in ("build", "index", "rebuild"):
        # `/ckg rebuild` 等价于强制全量：名字本身就表达了「重建」的意图
        if op == "rebuild" and "force" not in rest:
            rest = (rest + " --force").strip()
        cmd_build(rest)
    elif op in ("query", "q", "search", "find"):
        cmd_query(rest)
    elif op in ("clear", "rm", "del", "delete"):
        cmd_clear(rest)
    elif op in ("status", "st", "info"):
        cmd_status(rest)
    else:
        # 手快的人常直接敲 `/ckg 某个函数名`：按检索处理，比报错友好
        cmd_query((op + " " + rest).strip())
