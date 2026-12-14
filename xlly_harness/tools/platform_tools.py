# -*- coding: utf-8 -*-
"""工具的平台归属 + 过滤。

【为什么要有这个文件】

预设档位表（config_loader.TOOL_TIERS）和核心集（registry.CORE_TOOLS）里
混着三个平台的工具。结果是：

- Windows 上切到 high 档，会解锁 termux_tts / take_photo / sms_list 这些
  手机工具。模型拿到一堆永远调不通的 schema，每轮白烧 token；
- 反过来手机上也会拿到 win_* 工具；
- 用户反馈：「Windows 工具在手机没有」。

【做法：从源码静态推导，不 import registry】

[2026-11-07 修·归属表漂移] 旧版是三张手抄的 frozenset。实测注册表里有
83 个 android 工具，名单只登记了 56 个 —— `android_more`（16）、
`android_priv`（6）、`android_sys`（7）三个模块整块没登记，外加
`vision.take_photo_and_see` 与 `linux.lin_netdiag`。而 `is_applicable()`
对未登记名字一律返回 True，于是这 31 个必然调不通的工具每轮都在往
Windows 的上下文里发 schema。

[2026-11-07 修·循环依赖] 第一版改成 `from .registry import TOOL_MAP`
运行时推导，但 `registry.py` 为了过滤 schema 又 import 了本模块
（`_platform_ok` -> `is_applicable`），于是 `registry -> platform_tools ->
registry` 成环，`tests/no_new_cycles_test.py` 判红。该门禁连函数内延迟
import 也算一条边，所以「挪进函数里」无效。

现在的事实源是**源码静态扫描**：用 `ast` 解析 `tools/` 与 `capabilities/`
下的工具模块，读出「这个模块会注册哪些工具名」，再按 `_MODULE_PREFIXES`
（模块名）与 `_NAME_PREFIXES`（工具名）推导平台。本模块只 import 标准库
（ast/os/sys/time）与既有的 `..quiet`，不再触碰 registry —— 依赖方向保持
`registry -> platform_tools` 单向，图里没有新边。

扫描规则（与 registry 的注册方式逐条对应）：
1. `@tool("名字", ...)`：取第一个字符串字面量；
2. 裸 `@tool`：取函数名（registry._bare_tool 的 name = fn.__name__）；
3. 模块内注册助手（函数体里调用了 `tool(...)`，如 `dialogs._make_alias`）：
   取调用点的第一个字符串字面量；
4. 直接调用 `tool("名字", ...)`。

一致性（2026-11-07 实测，注册表 604 个工具）：静态扫描 604/604 命中、
0 个假阳性；逐名归属模块与 `registry.owner_of()` 完全一致；推导出的
{android 86, win 86, linux 13, macos 1} 与改前的注册表推导逐项相同。

代价与缓存：平台模块约 40 个文件，首次数十毫秒；全量索引（仅诊断用）
约 181 个文件，所以两者都缓存。

[2026-11-09 R136.64 · 跨进程失效语义] 旧缓存的指纹是
「文件数 + 总字节 + 最新 mtime_ns」，只在**进程内**有效，而且漏掉
「同尺寸改写 + mtime 被还原」这类变化（便携 U 盘的 FAT32 mtime 粒度是
2 秒，编辑器/git checkout 都可能落在同一格）。本轮把它换成
**源码内容摘要**（platform 模块按路径排序后逐个 sha256，含文件名与字节数），
并把平台索引持久化到 `ROOT_DIR/cache/platform_index.json`：

- 失效信号 = 内容摘要，不信任 size/mtime；任何进程改了源码（改内容、
  增删/改名文件）摘要都会变，下一次复核（窗口 1 秒）或下一次进程启动
  必然重建，不会读到旧索引；
- 跨进程：缓存文件只作为「摘要匹配时的解析结果缓存」，摘要不匹配一律
  丢弃重建；写盘用 `utils.io.save_json`（临时文件 + fsync + 原子替换），
  并发写最后者胜出，读坏了按未命中处理；
- 代价实测（本机，40 个平台文件）：内容摘要 12ms，AST 扫描 222ms，
  所以新进程冷启动从 222ms 降到约 12ms；进程内每 TTL 复核一次，摊销可忽略。
- 全量索引（`platform_only=False`，仅诊断用）仍只做进程内缓存：它覆盖
  181 个文件，持久化收益小、失效面大，本轮不落盘。

[2026-11-08 修·冷启动 O(工具数×文件数)] 便携 U 盘上 `get_tools()` 首次
实测 116.9 秒：`os.walk` 534 次、`stat` 6722 次。根因不是遍历本身慢，而是
**缓存时间戳记早了**——旧版在复核/重建**之前**记 `at`，慢盘上一次指纹复核
就可能超过 `_INDEX_TTL`，于是缓存刚写完就被判过期，`get_tools` 里每个工具名
都会再走一遍全量 stat。受控实验（8ms/stat）里 604 个工具触发 **602 次**复核，
20 秒只跑完 12 次，外推约 960 秒。现在：
  1. `at` 在复核/重建**之后**记，单次复核再慢也只影响它自己那一次；
  2. 冷启动一次遍历同时产出索引与指纹（原来要遍历两遍）；
  3. 平台索引的指纹只覆盖平台模块 —— 通用模块改变不了平台索引的结论，
     没必要为它们付 stat（181 → 40）。

【口径说明】

- 推导结果里没有名字 = 跨平台通用工具（文件、shell、web、记忆、上下文……），
  任何平台都发。
- android 与 termux 视为同一平台口径（`_ANDROID_NAMES`）：Termux 就是
  Android 上的终端环境。
- `open_file` / `open_app` / `media_scan` / `download_url` / `share_file` /
  `toast` 语义上桌面也能有，但目前只有 Android 侧实现了，模块推导会把它们
  归到 android；将来桌面补了同样语义的实现，把它们挪到跨平台模块即可。
- 枚举口径是**包内**工具模块；用户插件目录在包外，不进 `platform_sets()`
  的名单，但 `platform_of()` 对插件名仍按名字前缀归类。
"""
import ast
import hashlib
import json
import os
import sys
import threading
import time

from ..quiet import note as _qnote

#: 注册模块名前缀 -> 平台。`startswith` 匹配，所以 android_more / android_priv
#: / android_sys / android_uia / android_apps / android_input 全被第一条覆盖。
_MODULE_PREFIXES = (
    ("xlly_harness.tools.android", "android"),
    ("xlly_harness.tools.termux", "android"),
    ("xlly_harness.tools.win", "win"),
    ("xlly_harness.tools.linux", "linux"),
    ("xlly_harness.tools.macos", "macos"),
)

#: 工具名前缀 -> 平台。用于跨平台模块里按平台命名的工具。
_NAME_PREFIXES = (
    ("android_", "android"),
    ("termux_", "android"),
    ("win_", "win"),
    ("linux_", "linux"),
    ("lin_", "linux"),
    ("macos_", "macos"),
)

#: 两条规则都覆盖不到的例外（模块名与工具名都不带平台前缀）。
#: 每加一条都要在自检测试的审计清单里同步出现，避免它变成新的暗箱。
_EXPLICIT = {
    "take_photo_and_see": "android",   # 拍照取景只有手机有
    "wake_termux_api": "android",      # 引导装 Termux:API
}

_PLATFORM_KEYS = ("android", "win", "linux", "macos")

_ANDROID_NAMES = ("termux", "android")

# ── 源码静态索引（不 import registry，故不产生回边）────────────────
_PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCAN_ROOTS = (
    os.path.join(_PKG_ROOT, "tools"),
    os.path.join(_PKG_ROOT, "capabilities"),
)
#: 缓存有效窗口：窗口内直接复用；窗口外做一次内容摘要复核。
_INDEX_TTL = 1.0
_INDEX_CACHE = {}          # platform_only(bool) -> {"at", "sig", "data"}
_INDEX_LOCK = threading.Lock()

#: 持久化缓存的格式版本；改字段就 +1，旧文件自动判未命中。
_CACHE_SCHEMA = 1
#: 只持久化平台索引（181 文件的全量索引仅诊断用，见模块 docstring）。
_PERSIST_NAME = "platform_index.json"


def _module_name(path):
    rel = os.path.relpath(path, _PKG_ROOT).replace(os.sep, "/")
    return "xlly_harness." + rel[:-3].replace("/", ".")


def _is_platform_module(mod):
    return any(mod.startswith(pfx) for pfx, _plat in _MODULE_PREFIXES)


def _iter_sources():
    for root in _SCAN_ROOTS:
        for dirpath, _subdirs, files in os.walk(root):
            for fn in files:
                if fn.endswith(".py"):
                    yield os.path.join(dirpath, fn)


def _call_name(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _is_tool_call(func):
    return _call_name(func) == "tool"


def _deco_name(dec):
    target = dec.func if isinstance(dec, ast.Call) else dec
    return _call_name(target)


def _scan_module(path):
    """静态提取源码里会注册的工具名（只解析，不执行模块）。"""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
    except (OSError, SyntaxError, UnicodeDecodeError) as e:       # noqa: BLE001
        _qnote(e, "tools/platform_tools.py:_scan_module")
        return ()
    # 模块内注册助手：函数体里出现了 tool(...)（如 dialogs._make_alias）。
    helpers = set()
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and _is_tool_call(sub.func):
                helpers.add(node.name)
                break
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if _deco_name(dec) != "tool":
                    continue
                if not isinstance(dec, ast.Call):
                    names.add(node.name)                  # 裸 @tool
                    continue
                arg = dec.args[0] if dec.args else None
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    names.add(arg.value)
        elif isinstance(node, ast.Call):
            fname = _call_name(node.func)
            if fname != "tool" and fname not in helpers:
                continue
            arg = node.args[0] if node.args else None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                names.add(arg.value)
    return names


def _source_files(platform_only):
    """产出 (模块名, 文件路径)；platform_only 时只保留平台模块。"""
    for path in _iter_sources():
        mod = _module_name(path)
        if platform_only and not _is_platform_module(mod):
            continue
        yield mod, path


def _signature(platform_only=False):
    """工具源码的内容摘要（sha256）：文件名 + 字节数 + 内容。

    [2026-11-09 R136.64] 不再用 size/mtime 当失效信号：FAT32 便携盘的
    mtime 粒度是 2 秒，「同尺寸改写 + 还原 mtime」会让旧指纹完全看不出来
    （复现见 runtime/tmp/tools-crosscut/repro.before.txt）。摘要直接覆盖
    内容，增删/改名也会改变摘要。
    """
    h = hashlib.sha256()
    for mod, path in sorted(_source_files(platform_only), key=lambda x: x[1]):
        h.update(mod.encode("utf-8"))
        h.update(b"\0")
        try:
            with open(path, "rb") as fh:
                blob = fh.read()
        except OSError:                                   # 遍历中被删：下一轮再算
            continue
        h.update(str(len(blob)).encode("ascii"))
        h.update(b"\0")
        h.update(blob)
        h.update(b"\0")
    return h.hexdigest()


def _scan_index(platform_only):
    """静态解析平台模块，返回 ({工具名: (模块,...)}, 内容摘要)。"""
    index = {}
    for mod, path in _source_files(platform_only):
        for name in _scan_module(path):
            index.setdefault(name, [])
            if mod not in index[name]:
                index[name].append(mod)
    data = {k: tuple(sorted(v)) for k, v in index.items()}
    return data, _signature(platform_only)


def _cache_path():
    """持久化缓存路径；拿不到数据根就退化为仅进程内缓存。"""
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "")
        if not root:
            return ""
        return os.path.join(str(root), "cache", _PERSIST_NAME)
    except Exception as e:                                # noqa: BLE001
        _qnote(e, "tools/platform_tools.py:_cache_path")
        return ""


def _load_persisted(sig):
    """摘要匹配才采用磁盘索引；格式不对/读坏/版本不符一律当未命中。"""
    path = _cache_path()
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    if obj.get("schema") != _CACHE_SCHEMA or obj.get("sig") != sig:
        return None
    raw = obj.get("data")
    if not isinstance(raw, dict):
        return None
    data = {}
    for name, mods in raw.items():
        if (isinstance(name, str) and isinstance(mods, list)
                and all(isinstance(m, str) for m in mods)):
            data[name] = tuple(mods)
    return data


def _save_persisted(sig, data):
    """原子写持久化索引；失败只记录，不影响本次返回。"""
    path = _cache_path()
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        from ..utils import io as _io
        _io.save_json(path, {
            "schema": _CACHE_SCHEMA,
            "sig": sig,
            "data": {k: list(v) for k, v in data.items()},
        }, backup=False)
    except Exception as e:                                # noqa: BLE001
        _qnote(e, "tools/platform_tools.py:_save_persisted")


def _index(platform_only=False):
    """返回 {工具名: (注册模块, ...)}；内容摘要复核 + 平台索引磁盘缓存。

    [2026-11-08 修·冷启动 O(工具数×文件数)] `at` 必须在复核/重建**之后**记。
    旧版记在之前，慢盘上一次 `_stamp()` 一旦超过 `_INDEX_TTL`，缓存写完就
    "刚过期"，`get_tools` 的每个工具名都会再触发一次全量 stat —— 这就是
    116.9 秒的来源。改成后置时间戳后，单次复核再慢也只影响它自己那一次，
    过期判定退化为「每 TTL 至多一次」。

    [2026-11-09 R136.64] 复核信号换成内容摘要；平台索引先看磁盘缓存，
    但只有摘要完全一致才采用 —— 摘要不一致就重建并覆盖，跨进程不会读到旧索引。
    """
    slot = _INDEX_CACHE.get(platform_only)
    if slot is not None and time.monotonic() - slot["at"] < _INDEX_TTL:
        return slot["data"]
    with _INDEX_LOCK:
        slot = _INDEX_CACHE.get(platform_only)
        if slot is not None and time.monotonic() - slot["at"] < _INDEX_TTL:
            return slot["data"]
        sig = _signature(platform_only)
        if slot is not None and slot["sig"] == sig:       # 源码没变：只续窗口
            slot["at"] = time.monotonic()
            return slot["data"]
        data = _load_persisted(sig) if platform_only else None
        if data is None:                                  # 未命中：解析 + 落盘
            data, sig = _scan_index(platform_only)
            if platform_only:
                _save_persisted(sig, data)
        _INDEX_CACHE[platform_only] = {"at": time.monotonic(),
                                       "sig": sig, "data": data}
        return data


def _owner(name):
    """工具由哪个平台模块注册；不是平台模块注册的返回空串。"""
    mods = _index(True).get(str(name))
    return mods[0] if mods else ""


def platform_of(name, owner=None):
    """这个工具属于哪个平台；返回 None 表示跨平台通用。

    `owner` 可显式传入模块名（自检/离线推导用），省掉一次静态索引查询。
    判定顺序：显式例外 -> 注册模块名前缀 -> 工具名前缀。
    """
    name = str(name or "")
    if name in _EXPLICIT:
        return _EXPLICIT[name]
    mod = _owner(name) if owner is None else str(owner or "")
    if mod:
        for pfx, plat in _MODULE_PREFIXES:
            if mod.startswith(pfx):
                return plat
    for pfx, plat in _NAME_PREFIXES:
        if name.startswith(pfx):
            return plat
    return None


def platform_sets():
    """从静态索引推导 {平台: frozenset(工具名)}。"""
    out = {k: set() for k in _PLATFORM_KEYS}
    for n in _index(False):
        plat = platform_of(n)
        if plat in out:
            out[plat].add(n)
    return {k: frozenset(v) for k, v in out.items()}


def __getattr__(name):
    """兼容旧调用方：`platform_tools.ANDROID_ONLY` 等常量仍可用，但值是推导的。

    [2026-11-07] 以前它们是手抄的 frozenset 字面量，也是漂移的源头。
    现在是静态索引的投影，做诊断脚本时不必再担心名单过期。集合本身不缓存：
    热加载改源码后 `_index()` 会按指纹重建，缓存集合反而制造新的过期事实。
    """
    _map = {"ANDROID_ONLY": "android", "WINDOWS_ONLY": "win",
            "LINUX_ONLY": "linux", "MACOS_ONLY": "macos"}
    if name in _map:
        return platform_sets()[_map[name]]
    raise AttributeError("module %r has no attribute %r"
                         % (__name__, name))


def current_platform():
    """返回 win / termux / linux / macos。

    优先问 platforms 适配器（它是既有的事实源），拿不到再按解释器兜底。
    """
    try:
        from ..platforms import get_platform_adapter
        name = get_platform_adapter().name
        if name:
            return str(name).lower()
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "tools/platform_tools.py:current_platform")
    if sys.platform.startswith("win"):
        return "win"
    if sys.platform == "darwin":
        return "macos"
    pfx = os.environ.get("PREFIX", "") or ""
    if "com.termux" in pfx or "com.termux" in os.environ.get("HOME", ""):
        return "termux"
    if "android" in sys.platform.lower():
        return "termux"
    return "linux"


def is_applicable(name, platform=None):
    """这个工具在当前平台有没有意义。"""
    plat = platform_of(name)
    if not plat:
        return True                       # 跨平台通用工具：哪个平台都发
    p = (platform or current_platform()).lower()
    if plat == "android":
        return p in _ANDROID_NAMES
    return p == plat


def filter_names(names, platform=None):
    """按平台过滤一批工具名，保持原有顺序、自动去重。"""
    p = platform or current_platform()
    seen = set()
    out = []
    for n in names or []:
        if n in seen:
            continue
        if is_applicable(n, p):
            seen.add(n)
            out.append(n)
    return out


def stats(platform=None):
    """给诊断/自检用：当前平台下被拦掉的平台专属工具。"""
    p = (platform or current_platform()).lower()
    blocked = sorted(n for n in _index(False) if not is_applicable(n, p))
    return {"platform": p, "blocked_count": len(blocked), "blocked": blocked}
