"""工具检索：按需发现并解锁。"""
import re

from .registry import tool

# [2026-11-07] 检索分词/打分只依赖标准库；不引入分词库或 embedding。
_ASCII_RE = re.compile(r"[a-z0-9][a-z0-9_+#.\-]*")
_CJK_RE = re.compile(r"[\u3400-\u9fff]+")
#: 疑问词/口语填充，不作为检索词：否则“什么/这个/一下”会把所有工具拉平。
_ZH_FILLER = frozenset((
    "什么", "怎么", "这个", "那个", "一下", "看看", "帮我", "可以",
    "现在", "一个", "是不", "不是", "有没有", "这份", "那份", "这些",
    "那些", "我想", "我要", "请帮", "给我", "把它", "把这份", "为什么",
    "哪个", "哪些", "几天", "里的", "出来", "存在", "能力", "功能", "东西",
    "情况",
))

#: 中文口语 -> 工具名/描述里真实会出现的英文词根。
#: [2026-10-10 新增] 由来（实测）：原实现是"按空格/逗号切词，再拿每个 ≥2 字的词
#: 去 name+description 里做子串匹配"。英文词根（job/batch/ckg…）能命中，但项目
#: 的用户就是中文说话者：`find_tools("查后台任务")`、`("跑测试")`、`("浏览器截图")`、
#: `("改配置")`、`("断点续跑")` **5/5 全部返回「未找到」**。工具就在注册表里（540 个），
#: 而模型摸不到 —— 这是"不知道自己不知道"最典型的一种故障。
#: 这里不引入分词库（本项目铁律：零新增第三方依赖），只做一张小而准的映射表。
_ZH_ALIAS = {
    "后台": ("job", "background", "bg"), "任务": ("job", "task", "queue"),
    "进程": ("process", "proc", "job", "kill"), "测试": ("test", "pytest", "syntax"),
    "跑测试": ("test", "pytest"), "断点": ("checkpoint", "resume", "task"),
    "续跑": ("resume", "checkpoint"), "截图": ("screenshot", "capture", "shot"),
    "屏幕": ("screen", "screenshot", "display"), "配置": ("config", "preset", "setting"),
    "设置": ("config", "setting", "preset"), "电量": ("battery", "power"),
    "电池": ("battery", "power"), "记忆": ("memory", "recall", "remember", "episode"),
    "知识": ("rag", "ckg", "knowledge", "vector"), "知识库": ("rag", "ckg", "vector", "index"),
    "检索": ("search", "query", "rag", "ckg"), "索引": ("index", "rag", "ckg"),
    "向量": ("vector", "embed", "rag"), "计划": ("plan", "emit", "mode"),
    "目标": ("goal", "autopilot"), "专家": ("team", "expert", "subagent"),
    "子任务": ("subagent", "team", "parallel"), "并行": ("parallel", "orchestrator"),
    "工作流": ("workflow", "pipeline"), "定时": ("schedule", "cron", "timer"),
    "插件": ("plugin", "hotload"), "日志": ("log", "tail", "trace"),
    "脱敏": ("redact", "secret", "mask"), "权限": ("permission", "approve", "confirm"),
    "确认": ("confirm", "approval", "ask"), "审批": ("approve", "approval", "auto_approve"),
    "安全": ("safety", "guard", "sentinel", "security"), "审计": ("audit", "sec_"),
    "网络": ("net", "http", "ping", "proxy"), "下载": ("download", "fetch", "url"),
    "上传": ("upload", "post"), "浏览器": ("browser", "web", "page"),
    "手机": ("android", "termux", "adb", "phone"), "安卓": ("android", "adb"),
    "截图识别": ("ocr", "vision", "see_"), "图片": ("image", "photo", "picture", "ocr"),
    "语音": ("tts", "speak", "audio", "voice"), "音频": ("audio", "volume", "tts"),
    "文档": ("docx", "word", "markdown", "pdf"), "表格": ("xlsx", "excel", "csv", "table"),
    "幻灯片": ("pptx", "ppt", "slide"), "代码": ("code", "ast", "syntax", "diff"),
    "脚手架": ("scaffold", "template", "devkit"), "备份": ("backup", "restore", "rollback"),
    "回滚": ("rollback", "restore", "backup"), "恢复": ("restore", "resume", "rollback"),
    "升级": ("upgrade", "self_upgrade", "update"), "自检": ("self_check", "health", "diagnose"),
    # 「自己修 bug」这类说法实测漏网（13/14）：补"自我修复"这一族的精准映射。
    # 只登记这些 2 字词，不写宽泛的"修"，否则会把 patch/repair 类工具全捞进来。
    "自我": ("self_", "upgrade", "mode"), "自查": ("self_check", "diagnose"),
    "修复": ("upgrade_fix", "repair", "fix"), "排查": ("diagnose", "check", "audit"),
    "诊断": ("diagnose", "health", "doctor"), "技能": ("skill", "learn"),
    "经验": ("lesson", "learn", "reflect"), "反思": ("reflect", "critic", "review"),
    "成本": ("cost", "usage", "balance", "token"), "余额": ("balance", "cost"),
    "批处理": ("batch", "task"), "脚本": ("batch", "script", "task"),
    "压缩": ("compress", "compact", "trim"), "上下文": ("context", "compact", "trim"),
    "会话": ("session", "conversation"), "工作区": ("workspace", "cwd"),
    "窗口": ("window", "win_", "hotkey"), "快捷键": ("hotkey", "key", "press"),
    "剪贴板": ("clipboard", "paste", "copy"), "桌面": ("desktop", "win_", "uia"),
    # [2026-11-07 实测补表] 20 条中文基准里 8 条零结果，缺的正是这些常用说法；
    # 每条都对应 name/description 里真实存在的英文词根，不做猜测性扩展。
    "网页": ("web", "browser", "page", "http"), "文件": ("file", "doc", "path"),
    "文件夹": ("dir", "folder", "directory", "path"),
    "搜索": ("search", "query", "rag", "ckg"), "总结": ("summary", "digest", "recap"),
    "对话": ("session", "conversation", "chat"), "系统": ("system", "sys", "os", "platform"),
    "信息": ("info", "status", "detail", "system"), "内容": ("content", "text", "body"),
    "导出": ("export", "xlsx", "csv", "save"), "报错": ("error", "exception", "bug", "fix"),
    "函数": ("function", "code", "ast", "code_analyze"),
    "分析": ("analyze", "explain", "inspect", "diagnose"),
    "文字": ("text", "ocr"), "识别": ("ocr", "recognize", "vision", "see_"),
    "喜欢": ("preference", "like", "remember"), "偏好": ("preference", "like"),
    "上次": ("recall", "history", "recent", "previous", "last"), "端口": ("port", "net", "listen"),
    "方案": ("plan", "solution", "design"), "每天": ("daily", "everyday", "schedule"),
    "信号": ("signal", "rssi", "strength"),
    # 单字只在语义足够专一时才登记，避免“一/大/个”这类高频字制造噪声。
    "屏": ("screenshot", "screen", "shot"), "记": ("remember", "episode", "memory"),
    "聊": ("session", "conversation", "chat", "history", "recall"),
}

#: 细分前缀 -> 类目名，用于「一个词都没命中」时给出分类视角而不是干巴巴的"未找到"。
_CATEGORY_HINT = {
    "job_": "后台任务", "batch_": "批量脚本", "task_": "任务断点",
    "ckg_": "代码知识库", "rag_": "文档知识库", "context_": "上下文治理",
    "permission_": "权限", "sec_": "安全审计", "apk_": "APK 审计",
    "win_": "Windows 桌面", "android_": "Android 设备", "adb_": "ADB",
    "uia": "UI 自动化", "browser_": "浏览器", "office_": "Office 文档",
    "create_": "文档生成", "file_": "文件", "plugin_": "插件",
    "skill_": "技能", "auto_learn": "学习", "team_": "专家团",
    "spawn_": "子 agent", "trace_": "执行追踪", "log_": "日志",
    "image_": "图像", "audio_": "音频", "tts": "语音合成",
    "cron": "定时任务", "sched": "定时任务", "workflow": "工作流",
}


def _dedup(items):
    seen, out = set(), []
    for x in items:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _tokens(query):
    """查询 -> 直接检索词：ASCII 词 + 中文整段 + 中文二元词（去填充词）。"""
    q = str(query or "").lower()
    out = []
    for m in _ASCII_RE.finditer(q):
        w = m.group(0).strip(".-_")
        if len(w) >= 2:
            out.append(w)
    for m in _CJK_RE.finditer(q):
        run = m.group(0)
        if len(run) >= 2:
            out.append(run)
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg not in _ZH_FILLER:
                out.append(bg)
    return _dedup(out)


def _alias_groups(keywords):
    """按来源中文词分组：同一词的同义词只计一次，避免“端口”靠 port+net 叠分。"""
    groups = []
    for kw in keywords:
        if kw.isascii():
            continue
        found = []
        for n in (4, 3, 2, 1):
            if n > len(kw):
                continue
            for i in range(len(kw) - n + 1):
                for alias in _ZH_ALIAS.get(kw[i:i + n], ()):
                    if alias not in found:
                        found.append(alias)
        if found:
            groups.append(found)
    return groups


def _expand_zh(keywords):
    """中文词 -> 英文词根。按 1~4 字词条扫描，长词优先（'文件夹' 可整体命中）。"""
    return _dedup([a for g in _alias_groups(keywords) for a in g])


def _score(keywords, tools, aliases=(), groups=()):
    """直接词与别名词根合并打分，不再二选一。

    权重：直接词命中 name +4 / desc +1；别名词根命中 name +3 / desc +1；
    命中 name 的下划线分段再 +2/+1（'pdf' 命中 pdf_read 的整段比子串强）。
    同分按名字长度再按字典序，保证每次都收敛到同一个 top1。
    """
    direct = _dedup([str(k).lower() for k in keywords if k])
    infer = _dedup([str(a).lower() for a in aliases if a and a not in direct])
    scored = []
    for t in tools:
        fn = t["function"]
        name = fn["name"].lower()
        desc = (fn.get("description") or "").lower()
        segs = set(re.split(r"[_\-.]", name))
        s = 0
        for kw in direct:
            if kw in name:
                s += 4
                if kw in segs:
                    s += 2
            if kw in desc:
                s += 1
        for kw in infer:
            if kw in name:
                s += 3
                if kw in segs:
                    s += 1
            if kw in desc:
                s += 1
        for als in groups:
            best = 0
            for kw in als:
                if kw in direct:
                    continue
                sc = 0
                if kw in name:
                    sc = 3 + (1 if kw in segs else 0)
                if kw in desc:
                    sc = max(sc, 1)
                best = max(best, sc)
            s += best
        if s > 0:
            scored.append((s, t))
    scored.sort(key=lambda x: (-x[0], len(x[1]["function"]["name"]),
                               x[1]["function"]["name"]))
    return scored


def _rank(query, tools):
    """生产路径的排序入口：分词 -> 中文扩展 -> 合并打分。"""
    kws = _tokens(query)
    return _score(kws, tools, groups=_alias_groups(kws))


@tool("find_tools",
      "按需求搜索可用工具。搜索结果会自动解锁匹配的工具，下一轮你就能调用。"
      "当你需要手机状态、事件、工作流、记忆/知识库、自我升级、配置等"
      "专业能力而核心工具不够用时，先调它。",
      {"query": {"type": "string",
                 "description": "用中文描述你要做什么，例如 '查手机电量'、'修改配置'、'索引文档到知识库'"}},
      ["query"])
def _find_tools(query):
    from .registry import TOOLS, unlock, list_all_names
    # [2026-11-07] 中文扩展并入正常路径：旧实现只在“零结果”时兜底，
    # 非零但全错（20 条基准里 8 条零、6 条命中错工具）永远不会触发扩展。
    # 噪声地板：单个泛词在 description 里偶然出现（如“不存”）只有 1 分，
    # 不足以证明相关；name 命中至少 4 分，两个独立弱信号也 ≥2 分。
    scored = [(s, t) for s, t in _rank(query, TOOLS) if s >= 2]
    top = [t for _, t in scored[:8]]

    if not top:
        # [2026-10-10] 给分类视角，而不是只甩前 40 个名字：模型看到"后台任务 13 个"
        # 就知道该换个词再搜，而不是以为"这个能力不存在"。
        names = list_all_names()
        buckets = {}
        for n in names:
            for p, label in _CATEGORY_HINT.items():
                if n.startswith(p):
                    buckets.setdefault(label, []).append(n)
                    break
        ranked = sorted(buckets.items(), key=lambda x: -len(x[1]))[:12]
        cat = "；".join("%s(%d)" % (label, len(v)) for label, v in ranked)
        return (f"未找到匹配 '{query}' 的工具。\n"
                f"注册表里共有 {len(names)} 个工具，按类目分布：{cat}。\n"
                f"换个更具体的说法（例如 '后台任务'、'配置'、'截图'、'知识库'）"
                f"再试一次；若确认需要一次性拿到全部工具，调 unlock_all_tools 即可。")

    names = [t["function"]["name"] for t in top]
    # [2026-10-01] 标记为临时解锁：本回合用完（回合结束）自动锁回，
    # 避免每搜一次就永久多背几个工具的 schema。
    try:
        newly = unlock(names, transient=True)
    except TypeError:
        newly = unlock(names)

    lines = [f"找到 {len(top)} 个相关工具："]
    for t in top:
        fn = t["function"]
        lines.append(f"- {fn['name']}: {(fn.get('description') or '')[:80]}")
    if newly:
        lines.append(f"\n已临时解锁：{', '.join(newly)}，下一轮即可调用"
                     f"（本回合结束后会自动锁回）。")
    else:
        lines.append("\n这些工具之前已解锁。")
    return "\n".join(lines)


@tool("unlock_all_tools",
      "解锁全部工具，让模型自主选择用哪个（全开模式，重启后仍然有效）。"
      "用户说'工具全开''全部打开''让 agent 自己选''不要按需加载'时用这个。"
      "全开 = 把全部工具 schema 交给模型，属提权动作：必须二次确认 + 审计。",
      {}, [])
def _unlock_all():
    # [D4.6] unlock_all 需确认 + 审计（计划判据原文）。
    # reason 非空 => is_high_risk 恒真 => 二次确认必触发（不依赖 classifier 名单）。
    from ..safety.double_confirm import require_if_high_risk
    ok, msg = require_if_high_risk(
        "unlock_all_tools", {},
        reason="全开模式把全部工具 schema 交给模型，属提权动作，需二次确认")
    if not ok:
        return f"[权限未通过] {msg}"
    from .registry import set_unlock_all, list_all_names
    set_unlock_all(True)
    n = len(list_all_names())
    # 审计留痕（落 auto_approve.log，落盘前统一脱敏）
    try:
        from ..safety.auto_approve import _write_audit as _audit
        _audit({"kind": "unlock_all_tools", "action": "全开模式已开启",
                "count": n})
    except Exception:
        pass
    return (f"[ok] 已进入全开模式，当前共 {n} 个工具全部可用（含 pdf/vision/task "
            f"等能力模块与插件工具）。重启后依然有效。\n"
            f"要收回核心工具集，调 lock_all_tools。")


@tool("lock_all_tools",
      "退出全开模式，回到核心工具集。", {}, [])
def _lock_all():
    from .registry import lock_all, CORE_TOOLS
    lock_all()
    return f"[ok] 已退出全开模式，回到核心 {len(CORE_TOOLS)} 个工具"


@tool("list_unlocked",
      "列出当前已解锁的工具（核心工具之外的）。", {}, [])
def _list_unlocked():
    from .registry import _UNLOCKED, is_unlock_all, list_all_names
    if is_unlock_all():
        n = len(list_all_names())
        return (f"[全开模式] 当前所有 {n} 个已注册工具都可用"
                f"（含 capabilities 与插件工具）。")
    if not _UNLOCKED:
        return "(无已解锁工具)"
    return "已解锁：\n" + "\n".join(f"- {n}" for n in sorted(_UNLOCKED))
