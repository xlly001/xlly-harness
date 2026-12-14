"""快捷命令：TUI 本地直处理，不进 AI。

背景：用户在输入框说"新对话"这类短指令时，如果按普通消息发给 AI，
要走一整个模型往返（慢、费 token），而会话的创建/切换本可以本地完成。
本模块负责识别这类指令并直接执行——不经过 AI，也不改工作目录。

设计原则：
- 只在短输入上匹配（<= 24 字符、无换行），长文本一律放行给主流程
- 未命中的输入返回 None，调用方行为与原先完全一致
- 命中即本地执行（调 server API），返回给用户看的文本
- 新对话天然不改目录：只在当前工作区内新建空会话，cwd 保持不变

支持的说法：
  新对话 / 新会话 / 新聊天 / new chat / new session
  可带动词前缀：开个新对话 / 来一个新会话 / 新建对话 / 创建会话
  可带自定义名字：新对话 修bug   —— 重名自动加序号，绝不覆盖旧历史
  不带名字时自动命名 chat-MMDD-HHMM

故意不匹配的输入（避免误伤正常聊天）：
  "怎么开新对话？"（问句）、"不要新对话"（否定）、超长文本、多行文本
"""
import re
import time

from ..ui import C

# 通用动词前缀（可选）
_VERB = r"(?:开个?|开一个|来一个?|建个?|建立|创建|新建|起个?|换个?|换一个?)"
# 分支 A：自带"新"字的关键词，动词前缀可选（如：新对话 / 开个新会话）
_RE_A = re.compile(
    r"^\s*(?:给我|帮我|请)?\s*" + _VERB + r"?\s*"
    r"(新对话|新会话|新聊天|new chat|new session)\s*[:：]?\s*(.*?)\s*$",
    re.IGNORECASE)
# 分支 B：无"新"字（如：新建对话 / 创建会话），必须带动词
_RE_B = re.compile(
    r"^\s*(?:给我|帮我|请)?\s*" + _VERB + r"\s*"
    r"(对话|会话|聊天)\s*[:：]?\s*(.*?)\s*$",
    re.IGNORECASE)

# 名字里要剥掉的语气词尾巴
_TRAIL = "吧啊呀哦嘛呢喵啦~～。.!！"
# 出现这些词说明是问句/否定，不是指令
_SKIP_WORDS = ("怎么", "如何", "为什么", "能不能", "可以吗",
               "在哪", "哪里", "什么", "吗", "？", "?")


def parse(line):
    """解析"新对话"指令。返回 (是否命中, 自定义名字或空串)。"""
    s = (line or "").strip()
    if not s or "\n" in s or len(s) > 24:
        return False, ""
    low = s.lower()
    if low.startswith(("别", "不要", "不用", "取消", "莫")):
        return False, ""
    if any(w in s for w in _SKIP_WORDS):
        return False, ""
    m = _RE_A.match(s) or _RE_B.match(s)
    if not m:
        return False, ""
    name = (m.group(2) or "").strip().strip(_TRAIL).strip()
    return True, name


def _safe_name(name):
    """把用户给的名字清洗成可用作会话名的字符串。"""
    name = re.sub(r"[\\/:*?\"<>|\s]+", "-", str(name or "")).strip("-")
    return name[:40]


def _existing_names(client):
    """取现有会话名集合。

    [2026-09-29 fix] /v1/sessions 返回的是 [{name, msgs}, ...]，
    首版按字符串列表处理导致去重恒不生效（重名直接覆盖旧会话）。
    这里兼容两种格式：字典取 name 字段，纯字符串原样使用。
    """
    try:
        r = client.sessions()
        raw = (r or {}).get("sessions") or []
        names = set()
        for x in raw:
            if isinstance(x, dict):
                nm = x.get("name")
                if nm:
                    names.add(str(nm))
            else:
                names.add(str(x))
        return names
    except Exception:
        return set()


def _unique(client, base):
    """避免与现有会话重名：重名则追加 -2/-3…（绝不覆盖别人的历史）。"""
    existing = _existing_names(client)
    if base not in existing:
        return base
    i = 2
    while f"{base}-{i}" in existing:
        i += 1
    return f"{base}-{i}"


def new_chat(client, name=""):
    """在当前工作区创建并切换到新会话（不动目录）。

    返回 (ok, 会话名或错误信息)。
    """
    base = _safe_name(name) or time.strftime("chat-%m%d-%H%M")
    sn = _unique(client, base)
    try:
        r = client.new_session(sn)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    if not isinstance(r, dict):
        return False, "服务无响应"
    if r.get("error"):
        return False, str(r["error"])
    return True, r.get("session") or sn


def try_handle(line, client, status=None):
    """尝试把一行输入当作快捷命令处理。

    返回：
    - None  —— 未命中，交回主流程（行为不变）
    - str   —— 命中并已处理，返回给用户显示的文本
    """
    hit, name = parse(line)
    if not hit:
        return None
    ok, detail = new_chat(client, name)
    if ok:
        if isinstance(status, dict):
            status["session"] = detail
        return (f"{C.GREEN}[ok] 已新建对话 {detail}"
                f"（同一工作区 · 目录不变）{C.RESET}")
    return f"{C.RED}[!!] 新建对话失败：{detail}{C.RESET}"
