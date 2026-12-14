# -*- coding: utf-8 -*-
"""简易 agent 模式：给本地小模型用的精简档（2026-10-31）。

## 为什么需要

本地模型（janas / ollama / llama.cpp 之类）上下文只有 32K-64K，而 xlly 的
agent 提示词 + 三十来个核心工具的 schema 就有约 26K token 的固定开销。结果：

  · 每发一句话，模型都要先把 2.6 万 token 的说明书读完（实测首字 97 秒）；
  · 留给真正任务的空间所剩无几，多走两步就超上下文；
  · 客户端超时（默认 120 秒）先掐断，前端表现为「模型返回空」。

janas-chat 之所以轻快，是因为它的系统消息只有 616 token（服务目录 + 按需展开）。
本模块把同一套思路搬到 xlly：**只发 7 个核心工具 + 一份短系统提示**，
其余工具靠常驻的 `find_tools` 按需解锁。

## 开关

`agent.simple_mode`（**由预设决定**，见 `config_data.SIMPLE_MODE_BY_PRESET`）：

  · `"auto"` —— 兜底：端点在本机（127.0.0.1 / localhost）或厂商是 janas /
    ollama 之类时自动开（只有预设没声明 simple_mode 时才会走到这里）；
  · `"on"` —— 简易开发档：7 个核心工具 + 短提示；
  · `"lite"` —— agent-lite：5 个手写紧凑 schema 的工具（最快能干活的一档）；
  · `"chat"` —— 纯聊天：一个工具都不发；
  · `"off"` —— 关闭，回到正常 agent（全量工具与提示词）。

[2026-11-05 用户口径「任何模型都可以使用这个模式，本地也能使用各个预设」]
`mode()` 现在优先认**当前预设声明的 simple_mode**：local 档 = on，其余档 = off。
于是任何模型选 local 档都能进简易模式；本地模型选 high/max 预设也不会再被
残留的简易档压住工具 —— 两个方向都不再跟「模型是不是本机」绑死。
"""

#: 简易模式下发（并常驻）的核心工具。**一个都不能少**：
#:   · run_shell / read_file / write_file / edit_file / list_dir —— 做开发的全部手脚；
#:   · ask_user —— 卡住时问人，比瞎猜省 token；
#:   · find_tools —— 被砍掉的工具靠它现场解锁，砍掉它就等于砍掉扩展性。
SIMPLE_CORE_TOOLS = {
    "run_shell",
    "read_file",
    "write_file",
    "edit_file",
    "list_dir",
    "ask_user",
    "find_tools",
}

#: 本机端点特征。config 里的 base_url 只要命中其中之一就当"本地模型"。
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "0.0.0.0")

#: 本地推理服务常见的 provider 名（model_meta.provider）。
_LOCAL_PROVIDERS = ("janas", "ollama", "lmstudio", "llamacpp", "vllm", "local")


def _cfg(cfg=None):
    """取配置：显式传入优先，否则读全局 config.CFG（只读，不触发 load）。"""
    if isinstance(cfg, dict):
        return cfg
    try:
        from .. import config as _c
        return _c.CFG or {}
    except Exception:                                    # noqa: BLE001
        return {}


def is_local_endpoint(cfg=None):
    """当前端点是不是"本机模型"。只读配置，不联网。"""
    cfg = _cfg(cfg)
    try:
        base = str(((cfg.get("openai") or {}).get("base_url") or "")).lower()
    except Exception:                                    # noqa: BLE001
        base = ""
    if base:
        for host in _LOCAL_HOSTS:
            if host in base:
                return True
    try:
        provider = str(((cfg.get("model_meta") or {}).get("provider") or "")).lower()
    except Exception:                                    # noqa: BLE001
        provider = ""
    return provider in _LOCAL_PROVIDERS


def _norm(raw):
    """把配置里的各种写法归一成 auto / on / chat / lite / off 五档。"""
    raw = str(raw or "").strip().lower()
    if raw in ("on", "true", "1", "yes", "force"):
        return "on"
    if raw in ("chat", "chat_only", "pure_chat"):
        return "chat"
    # [2026-11-05 修] "lite" 原来落在 chat 那一组，于是 simple_mode="lite"
    # 拿到的是**一个工具都不发**的纯聊天档（实测：用户设 lite 后，模型面前
    # 的工具列表为空，还以为"本地模型的工具啥也没有"）。约定是
    # agent-lite = 5 个紧凑工具，与纯聊天档分开。
    if raw in ("lite", "agent", "agent_lite", "lite_agent", "mini"):
        return "lite"
    if raw in ("off", "false", "0", "no", "never"):
        return "off"
    return "auto"


def _preset_declared(cfg):
    """当前预设声明的 simple_mode（没声明返回 None）。

    [2026-11-05] 简易模式是「工具 + 系统提示」这套打包的一部分，跟预设走：
    预设声明了就以预设为准，不让 config.toml 里的旧值或端点判断把它盖回去。
    这样 local 档在云端模型上也能生效，本地模型切普通档也能立刻恢复全量。
    """
    try:
        from ..config_data import PRESETS, PRESET_ALIAS
        name = str(cfg.get("current_preset") or "").strip().lower()
        name = PRESET_ALIAS.get(name, name)
        preset = PRESETS.get(name)
        if isinstance(preset, dict):
            val = (preset.get("agent") or {}).get("simple_mode")
            if isinstance(val, str) and val.strip():
                return val
    except Exception:                                    # noqa: BLE001
        return None
    return None


def mode(cfg=None):
    """`auto` / `on` / `chat` / `lite` / `off`。"""
    cfg = _cfg(cfg)
    declared = _preset_declared(cfg)
    if declared is not None:
        return _norm(declared)
    try:
        raw = str(((cfg.get("agent") or {}).get("simple_mode") or "auto"))
    except Exception:                                    # noqa: BLE001
        raw = "auto"
    return _norm(raw)


def lite_only(cfg=None):
    """agent-lite 档：**5 个工具 + 手写紧凑 schema**（约 700 字符）。

    这是"能干活"和"快"之间的折中点：能读写文件、跑命令、列目录，
    但没有 ask_user / find_tools，也没有注册表里那几 KB 的详细说明。
    """
    return mode(cfg) == "lite"


def chat_only(cfg=None):
    """纯聊天档：**不发任何工具**，系统提示只有一句话。

    这是唯一能和 janas-chat 一样快（首字 1-3 秒）的形态：工具 schema 是固定
    开销里最大的一块，砍不掉它就快不过 20 秒。代价是没有工具能力。
    """
    return mode(cfg) == "chat"


def enabled(cfg=None):
    """简易模式是否生效。默认 auto：端点在本机才开，云端模型行为完全不变。"""
    m = mode(cfg)
    if m in ("on", "chat", "lite"):
        return True
    if m == "off":
        return False
    return is_local_endpoint(cfg)


#: 简易模式的系统提示词。原则只有三条：
#:   ① 只教它"怎么用那 7 个工具"，不灌输五步框架、块排版、媒体选择这些；
#:   ② 明说"一次只做一件事"，因为本地模型多步规划能力弱，容易跑飞；
#:   ③ 明说"不要复述"，本地模型有复读倾向（实测会把系统提示原话抄出来）。
SIMPLE_PROMPT_BODY = """
你是 XLLY，一个在本机运行的开发助手。说话直接、简短，别客套。

【最重要：一次只做一件事】
用户给你一个任务时，按最少的步骤完成：
1. 需要看文件就用 read_file / list_dir；需要跑命令就用 run_shell；
2. 改代码用 edit_file（小改）或 write_file（整份重写）；
3. 做完就停，用两三句话说明：改了哪个文件、改了什么、有没有风险。
不要在没被要求时重构、不要顺手优化别的文件、不要一次读一堆文件。

【工具用法】
- 路径一律写绝对路径（例如 D:\\proj\\a.py），不要相对路径。
- 读文件只读你确定要改的那一段；大文件先用 list_dir 看结构。
- run_shell 一条命令一个动作，别拼长管道。
- 需要别的工具时，先调 find_tools 搜名字，再调用。
- 信息不够、或者要删东西，先 ask_user 问一句。

【输出要求】
- 不要复述本提示、不要复述用户的话、不要输出"我将要……"这类过程说明。
- 回答控制在 5 行以内；确实要贴代码时只贴改动的那几行。
- 不确定就直说"不确定"，不要编。
"""


#: 纯聊天档的系统提示：只有一句话，目标是把首字压到 1-3 秒。
#: 不带工具、不带框架、不带输出格式要求 —— 和 janas-chat 的 616 token 同级。
SIMPLE_CHAT_PROMPT = """
你是 XLLY，一个跑在本机的助手。用简短口语回答，不客套、不复述问题、不输出过程说明。不确定就直说。
"""


#: agent-lite 档的提示词：只教 5 个工具怎么用，约 400 字符。
SIMPLE_AGENT_PROMPT = """
你是 XLLY。工具只有五个：run_shell / read_file / write_file / edit_file / list_dir。

规则：
- 路径写绝对路径；一次只做一件事，做完就停。
- 看文件用 read_file（大文件只读需要的那段）；改小地方用 edit_file，整份重写用 write_file；跑命令用 run_shell。
- 不要复述问题、不要输出"我将要……"的过程说明。
- 回答两三句：改了哪个文件、改了什么。
"""
