# -*- coding: utf-8 -*-
"""检索词扩展（2026-11-03）：同义词/缩写 + 英文拼写纠错，零依赖、确定性。

为什么需要：记忆检索是**字面匹配**（英文整词 + 中文 2-gram）。用户问
「配置写在哪」时，记忆里存的是 "config.toml 控制…" —— 一个词都不重合就召回 0；
手滑打成 "confg" 更是一条都搜不到。行业做法是 query expansion / spell-fix，
这里用纯标准库做最小可用版：

  · 同义词表：中↔英、常见缩写（配置↔config、依赖↔deps、性能↔perf…）；
  · 英文纠错：token 不在词表时，找编辑距离 1 的候选（只对长度 >=4 的纯 ASCII）；
  · 中文不做纠错（无模型时不可靠），只做同义词扩展与 2-gram 原样保留。

只扩展**查询**，不扩展文档索引 —— 否则同义词会污染文档词表与 IDF。
"""
from __future__ import annotations

import re

_ASCII_RE = re.compile(r"[A-Za-z0-9_]{2,}")

#: 中↔英 / 常见缩写（key 是触发词，值是要追加的检索词）
SYNONYMS = {
    "配置": ["config", "conf"],
    "记忆": ["memory"],
    "报错": ["error", "fail"],
    "错误": ["error"],
    "失败": ["fail", "error"],
    "依赖": ["deps", "depend"],
    "数据库": ["db", "sqlite"],
    "部署": ["deploy", "release"],
    "安装": ["install", "setup"],
    "测试": ["test", "spec"],
    "日志": ["log"],
    "权限": ["permission", "perm"],
    "模型": ["model", "llm"],
    "接口": ["api", "route", "endpoint"],
    "缓存": ["cache"],
    "上下文": ["context"],
    "工具": ["tool"],
    "会话": ["session"],
    "工作区": ["workspace"],
    "版本": ["version", "ver"],
    "安全": ["security", "safe"],
    "性能": ["perf", "performance"],
    "构建": ["build"],
    "编译": ["compile"],
    "运行": ["run", "runtime"],
    "文档": ["doc", "docs"],
    "路径": ["path"],
    "环境": ["env", "environment"],
    "变量": ["var", "variable"],
    "函数": ["func", "function"],
    "进程": ["process"],
    "线程": ["thread"],
    "服务": ["server", "service"],
    "客户端": ["client"],
    "网络": ["network", "net"],
    "文件": ["file"],
    "目录": ["dir", "directory"],
    "用户": ["user"],
    "项目": ["project"],
    "任务": ["task", "job"],
    "计划": ["plan"],
    "目标": ["goal"],
    "追踪": ["trace"],
    "指标": ["metric", "stats"],
    "评测": ["eval", "benchmark"],
}

#: 英文同义/缩写（键为小写 token）
_EN_SYNONYMS = {
    "config": ["configuration", "conf"],
    "cfg": ["config", "configuration", "conf"],
    "conf": ["config"],
    "configuration": ["config"],
    "db": ["database", "sqlite"],
    "database": ["db"],
    "deps": ["dependencies", "dependency"],
    "dependencies": ["deps", "dependency"],
    "dependency": ["deps", "dependencies"],
    "perf": ["performance"],
    "performance": ["perf"],
    "llm": ["model"],
    "model": ["llm"],
    "mem": ["memory"],
    "memory": ["mem"],
    "repo": ["repository"],
    "repository": ["repo"],
    "auth": ["authentication", "login"],
    "login": ["auth"],
    "env": ["environment"],
    "environment": ["env"],
    "func": ["function"],
    "function": ["func"],
    "doc": ["documentation", "docs"],
    "docs": ["documentation", "doc"],
    "dir": ["directory", "folder"],
    "folder": ["dir", "directory"],
    "thread": ["threading"],
    "proc": ["process"],
    "process": ["proc"],
    "api": ["endpoint", "route"],
    "endpoint": ["api", "route"],
    "route": ["api", "endpoint"],
    "test": ["spec", "pytest"],
    "spec": ["test"],
    "error": ["fail", "exception"],
    "fail": ["error"],
    "bug": ["defect", "issue"],
    "issue": ["bug"],
    "ver": ["version"],
    "version": ["ver"],
    "windows": ["win"],
    "win": ["windows"],
    "linux": ["posix"],
    "macos": ["mac", "darwin"],
}

#: 拼写纠错词表（只收本项目/开发者高频词；故意保持小：宁可不纠，不可乱纠）
_VOCAB = frozenset("""
config configuration context content compact command complete compile
database dependency dependencies deploy directory environment function
install memory message metric model network permission process project
route runtime schedule session sqlite storage system thread tool trace
version workspace windows linux macos darwin server service client
agent harness plugin provider token budget prompt history context
trace span stats eval benchmark policy inject prefix suffix
""".split())


def tokens(text):
    """纯 ASCII 词（小写） + 中文片段（原样）。检索词扩展只关心 ASCII。"""
    s = str(text or "")
    out = []
    for w in _ASCII_RE.findall(s):
        w = w.lower()
        if w not in out:
            out.append(w)
    return out


def _distance_one(a, b):
    """a 与 b 是否编辑距离 <= 1（含替换/插入/删除/相邻交换）。"""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if len(diff) == 1:
            return True
        if len(diff) == 2 and diff[1] == diff[0] + 1:
            # 相邻交换（confg -> conifg 这类）
            i, j = diff
            return a[i] == b[j] and a[j] == b[i]
        return False
    # 插入/删除：短的插一个字符后与长的相等
    short, long = (a, b) if len(a) < len(b) else (b, a)
    i = j = 0
    skipped = False
    while i < len(short) and j < len(long):
        if short[i] == long[j]:
            i += 1
            j += 1
            continue
        if skipped:
            return False
        skipped = True
        j += 1
    return True


def typo_fix(token):
    """给不在词表里的 ASCII token 找编辑距离 1 的词表候选；找不到返回原 token。"""
    t = str(token or "").strip().lower()
    if len(t) < 4 or t in _VOCAB:
        return t
    for cand in sorted(_VOCAB):
        if abs(len(cand) - len(t)) > 1:
            continue
        if _distance_one(t, cand):
            return cand
    return t


def expand(query, limit=12):
    """把查询扩成一组检索词（有序、去重、含原文）。

    顺序约定：原 query 在最前，随后是纠错词与同义词 —— 调用方可以只取前 N 个
    控制检索次数（SQLite 小库本地查，成本可忽略，但仍给上限）。
    """
    raw = str(query or "").strip()
    out, seen = [], set()

    def _add(x):
        x = str(x or "").strip()
        if not x:
            return
        if x.lower() in seen:
            return
        seen.add(x.lower())
        out.append(x)

    _add(raw)
    for tok in tokens(raw):
        fixed = typo_fix(tok)
        _add(fixed)
        for syn in (_EN_SYNONYMS.get(fixed, [])
                    + _EN_SYNONYMS.get(tok, [])):
            _add(syn)
    for key, syns in SYNONYMS.items():
        if key in raw:
            for syn in syns:
                _add(syn)
    return out[:max(1, int(limit))]
