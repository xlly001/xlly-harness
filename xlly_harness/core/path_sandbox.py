# -*- coding: utf-8 -*-
"""路径沙箱（path_sandbox）：候选路径是否落在根目录内。

一句话职责
----------
给文件类工具一个**只读、无副作用、不抛异常**的判定：把 ``root`` 与用户给的
``candidate`` 拼起来，回答「最终会落到根内的哪个绝对路径」以及「如果不允许，
是被哪一条规则拦下的」。本模块不打开、不创建、不删除、不写入任何文件。

对外只有一个主入口
------------------
:func:`resolve_within` 返回 ``(ok, resolved, reason_code)``：

* ``ok``：``True`` 才表示放行；
* ``resolved``：放行时是 ``realpath`` 之后的绝对路径（软链已解析）；被拒时
  规则能算出路径就给「本来会落到哪」，算不出（空串、绝对路径、盘符）就给 ``""``；
* ``reason_code``：:data:`REASON_CODES` 里的稳定常量，**不是**自由文本。
  给用户看的句子走 i18n key（:func:`message_key`），本模块只带 zh/en 兜底表。

判定顺序（写死，与实现里的 ``STEP n`` 注释一一对应）
----------------------------------------------------
STEP 0 前置：根目录必须存在且是目录（``os.stat``）。失败给 ``ROOT_*`` 码，不抛异常。
STEP 1 绝对路径：以单个 ``/`` 或 ``\\`` 开头 → ``ABSOLUTE``。
STEP 2 盘符 / UNC / 设备前缀：``C:``、``//``、``\\\\``、``\\\\?\\``、``\\\\.\\`` → ``DRIVE_OR_UNC``。
STEP 3 ``..`` 穿越：按 ``/`` 与 ``\\`` **双向**切段做栈式回退，越过根 → ``TRAVERSAL``。
STEP 4 Windows 特殊形态（**语法门**）：设备名 → ``DEVICE_NAME``；NTFS 备用数据流 →
       ``ALT_DATA_STREAM``；段尾空格/点 → ``TRAILING_DOT_OR_SPACE``。
STEP 5 规范化：``normpath(join(realpath(root), candidate))`` 仍在根内，否则 ``OUTSIDE_ROOT``。
STEP 6 ``realpath`` 复核：解析软链后必须在根内，否则 ``LINK_ESCAPE``。

顺序为什么不能换
----------------
- 先词法后 ``realpath``：``a/../../etc/passwd`` 在词法阶段就能定性（``TRAVERSAL``），
  不必依赖该路径在盘上是否存在——判定不因「文件没建」而变成另一种答案。
- **语法门必须在规范化之前**（与任务书字面顺序的唯一差异，见下节实测）：带 ``:``
  的段一旦交给 ``join``/``realpath``，前缀会被整段丢掉，形态检查再也拿不到原串。
- 设备名先于备用数据流：``CON:stream`` 同时命中两条，报更根本的设备名。

为什么 STEP 4 提前（实测，非口味）
----------------------------------
``ntpath`` 把 ``a:b`` 认成「盘符 a: 的驱动器相对路径」，于是：

    >>> os.path.join(r"C:\\tmp\\d", "sub", "a:b")
    'a:b'
    >>> os.path.realpath(r"C:\\tmp\\d\\sub\\a:b")
    'a:b'

按字面顺序「先 realpath 再判形态」，Windows 上 ``a/b:stream`` 会得到
``LINK_ESCAPE``（因为解析结果 ``a:b`` 已不在根内），而 POSIX 上 ``ntpath``
不生效、同一输入会得到 ``ALT_DATA_STREAM``——同一字符串两端两个码，
``ALT_DATA_STREAM`` 在 Windows 上永远不可达。改成「先语法后解析」后四端一致；
代价是 ``root/CON`` 这类路径先被形态规则吃下，不再报告「它指向设备」——
本模块拒绝即可，不需要区分拒绝的理由细到什么粒度。

大小写：不写平台分支，直接用 ``os.path.normcase``
------------------------------------------------
比较两侧都过 ``os.path.normcase``，所以行为完全等于底层平台：

* **Windows 折叠**（且把 ``/`` 换成 ``\\``）：``Root\\A`` 与 ``root/a`` 视为同一子树，
  大小写写错也能放行——这与 Windows 文件系统实际行为一致。
* **Linux / macOS(默认 APFS 大小写不敏感卷除外) 不折叠**：``Root/A`` 与 ``root/a``
  是两个不同路径。后果是：大小写写错的候选在 Linux 上**不会**被报错，而是被当成
  根内一个尚不存在的新路径放行（真去写就新建一个名字不同的文件/目录）。
  需要「必须命中已有文件」的调用方应自行 ``stat`` 复核，不要依赖本模块报错。

本模块的 ``normcase`` 也被用于 ``commonpath`` 的相等比较：Windows 上
``commonpath`` 保留输入大小写，若不折叠会出现「同一目录被判成两个」的经典误判。

符号链接 vs 硬链接
------------------
* **软链**：STEP 5 用 ``os.path.realpath`` 解析到最终目标，解析后越出根即
  ``LINK_ESCAPE``；解析后仍在根内的软链放行，``resolved`` 给的是目标路径。
* **硬链接**：**不检测**。硬链接没有「链接路径」可解析——根内那个名字**就是**
  文件本身，``realpath`` / ``stat`` / ``lstat`` 都看不出它另有根外名字，任何基于
  路径字符串的判定都不可能发现。若上层需要在硬链接维度设防，只能用
  ``st_dev/st_ino`` 与内容校验，那是本模块能力之外的事；此处明示「不检测」，
  不做静默放行式的假承诺。

平台无关的代价（明说，不藏）
----------------------------
STEP 1/2/4 全是纯字符串规则，**不按平台开关**，所以四端结论一致：

* Linux 上合法文件名 ``CON``、``a:b``、``name.``、``\\Windows`` 一律被拒；
* 换来的是同一份候选在 Windows / Linux / macOS / Termux 上得到同一个
  ``reason_code``，测试可跨端复现。文件类工具的目标是「别越界」，保守拒绝
  一个怪名字的代价，小于「Windows 放过、Linux 误判」的分裂行为。

无副作用与已知窗口
------------------
只调用 ``os.path.*``、``os.stat``、``os.path.realpath``、``str`` 方法；不 ``open``、
不 ``mkdir``、不 ``remove``、不写盘、不打印。``stat`` 失败一律返回结构化码。

**TOCTOU**：判定与真正打开之间有时间窗，期间软链可被替换。本模块只负责「判定
那一刻」；写操作的调用方应在拿到句柄后用 ``fstat`` 复核 ``st_dev/st_ino``。

零第三方依赖；无 ``os.name`` / ``platform.system`` 分支；无全局可变状态。
"""
from __future__ import annotations

import os
import re
import stat
from typing import Dict, Optional, Tuple

__all__ = [
    "OK",
    "ROOT_INVALID",
    "ROOT_MISSING",
    "ROOT_NOT_DIR",
    "ROOT_ERROR",
    "EMPTY",
    "NUL_BYTE",
    "ABSOLUTE",
    "DRIVE_OR_UNC",
    "TRAVERSAL",
    "OUTSIDE_ROOT",
    "LINK_ESCAPE",
    "DEVICE_NAME",
    "ALT_DATA_STREAM",
    "TRAILING_DOT_OR_SPACE",
    "RESOLVE_ERROR",
    "REASON_CODES",
    "MESSAGE_PREFIX",
    "resolve_within",
    "message_key",
    "describe",
]

# ── 稳定原因码 ────────────────────────────────────────────────
#: 放行。``ok=True`` 时 ``reason_code`` 恒为本值。
OK = "ok"
#: 根参数为空 / 不是 str 或 PathLike / 含 NUL。
ROOT_INVALID = "root_invalid"
#: 根目录不存在（``STAT`` 返回 ENOENT）。
ROOT_MISSING = "root_missing"
#: 根存在但不是目录（例如传了一个文件）。
ROOT_NOT_DIR = "root_not_dir"
#: 根 ``stat`` 失败但既非 ENOENT 也非类型问题（权限、IO 等）。
ROOT_ERROR = "root_error"
#: 候选为空串（或不是 str/PathLike）。
EMPTY = "empty"
#: 候选含 NUL 字节。
NUL_BYTE = "nul_byte"
#: STEP 1：候选是绝对路径。
ABSOLUTE = "absolute"
#: STEP 2：盘符、驱动器相对形式、UNC、``\\?\`` / ``\\.\`` 前缀。
DRIVE_OR_UNC = "drive_or_unc"
#: STEP 3：``..`` 越过根（含 ``a/../../etc/passwd``）。
TRAVERSAL = "traversal"
#: STEP 4：规范化后不在根内（跨盘、拼接异常）。
OUTSIDE_ROOT = "outside_root"
#: STEP 5：``realpath`` 解析后越出根（软链逃逸）。
LINK_ESCAPE = "link_escape"
#: STEP 6：Windows 设备名（``CON`` / ``NUL`` / ``COM1`` / ``LPT9`` …）。
DEVICE_NAME = "device_name"
#: STEP 6：NTFS 备用数据流（段内出现 ``:``，如 ``a/b:stream``）。
ALT_DATA_STREAM = "alt_data_stream"
#: STEP 6：某个路径段以空格或点结尾（``a./b``、``dir ``）。
TRAILING_DOT_OR_SPACE = "trailing_dot_or_space"
#: ``realpath`` 抛 ``OSError``（实际极少发生：非 strict 模式内部已吞异常）。
RESOLVE_ERROR = "resolve_error"

#: 全部原因码，顺序与判定顺序一致；测试据此校验「返回值必在集合内」。
REASON_CODES = (
    OK,
    ROOT_INVALID,
    ROOT_MISSING,
    ROOT_NOT_DIR,
    ROOT_ERROR,
    EMPTY,
    NUL_BYTE,
    ABSOLUTE,
    DRIVE_OR_UNC,
    TRAVERSAL,
    OUTSIDE_ROOT,
    LINK_ESCAPE,
    DEVICE_NAME,
    ALT_DATA_STREAM,
    TRAILING_DOT_OR_SPACE,
    RESOLVE_ERROR,
)

#: i18n key 前缀；每个码一个 key（``core.path_sandbox.reason.<code>``）。
MESSAGE_PREFIX = "core.path_sandbox.reason."

# ── 规则数据 ──────────────────────────────────────────────────
#: Windows 保留设备名（大小写不敏感；带扩展名同样保留，如 ``CON.txt``）。
_DEVICE_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
    + ["COM%d" % i for i in range(1, 10)]
    + ["LPT%d" % i for i in range(1, 10)]
)

#: 段切分：``/`` 与 ``\`` 都当分隔符（跨平台一致地识别 ``..`` 穿越）。
_SEG_SPLIT = re.compile(r"[\\/]+")
#: 盘符或驱动器相对形式：``C:``、``c:foo``、``C:\x``。
_DRIVE = re.compile(r"^[A-Za-z]:")
#: UNC / 设备命名空间前缀：``//``、``\\``、``\\?\``、``\\.\``、``/?/``。
_UNC = re.compile(r"^[\\/]{2}|^[\\/][?.][\\/]")

#: 用户可见文本的 zh/en 兜底；完整十语种在交付说明里给词条块，不写 i18n 文件。
_FALLBACK: Dict[str, Tuple[str, str]] = {
    OK: ("路径在根目录内", "path is inside the root"),
    ROOT_INVALID: ("根目录参数无效", "invalid root argument"),
    ROOT_MISSING: ("根目录不存在", "root directory does not exist"),
    ROOT_NOT_DIR: ("根路径不是目录", "root is not a directory"),
    ROOT_ERROR: ("根目录不可访问", "root is not accessible"),
    EMPTY: ("候选路径为空", "candidate path is empty"),
    NUL_BYTE: ("路径含 NUL 字节", "path contains a NUL byte"),
    ABSOLUTE: ("候选是绝对路径", "candidate is an absolute path"),
    DRIVE_OR_UNC: ("候选带盘符或 UNC/设备前缀",
                   "candidate has a drive, UNC or device prefix"),
    TRAVERSAL: ("路径用 .. 越出了根目录", "path escapes the root via .."),
    OUTSIDE_ROOT: ("规范化后落在根目录之外", "normalized path is outside the root"),
    LINK_ESCAPE: ("符号链接指向根目录之外",
                  "symbolic link resolves outside the root"),
    DEVICE_NAME: ("路径含 Windows 设备名", "path contains a Windows device name"),
    ALT_DATA_STREAM: ("路径含 NTFS 备用数据流",
                      "path contains an NTFS alternate data stream"),
    TRAILING_DOT_OR_SPACE: ("路径段以空格或点结尾",
                            "path segment ends with a space or dot"),
    RESOLVE_ERROR: ("路径解析失败", "path could not be resolved"),
}


# ── 内部工具 ──────────────────────────────────────────────────
def _as_text(value) -> Optional[str]:
    """把 str / PathLike 变成 str；其它类型与 bytes 一律返回 None。"""
    try:
        text = os.fspath(value)
    except TypeError:
        return None
    return text if isinstance(text, str) else None


def _segments(text: str):
    """按 ``/`` 与 ``\\`` 切段，丢掉空段与 ``.``（``..`` 保留给栈式回退）。"""
    return [seg for seg in _SEG_SPLIT.split(text) if seg not in ("", ".")]


def _escapes_root(candidate: str) -> bool:
    """STEP 3：候选的 ``..`` 是否越过根。

    用「深度计数器」而不是 ``normpath``：``a/../../etc/passwd`` 想到根外，
    但只要这段字面量还没被规范化，深度就已经变负；``a/../b`` 深度回落 0 再升，
    属根内折返，放行（``normpath`` 会把它折成 ``b``）。
    """
    depth = 0
    for seg in _segments(candidate):
        if seg == "..":
            depth -= 1
            if depth < 0:
                return True
        else:
            depth += 1
    return False


def _within(child: str, parent: str) -> bool:
    """``child`` 是否等于或位于 ``parent`` 之内（两侧 ``normcase`` 后比较）。

    ``normcase`` 是唯一的大小写口径：Windows 折叠、Linux 不折叠；同时它会把
    Windows 的 ``/`` 归一成 ``\\``，使 ``commonpath`` 的两个输入同形。
    跨盘 / 混用相对绝对时 ``commonpath`` 抛 ``ValueError``，一律判「不在内」。
    """
    try:
        common = os.path.commonpath([child, parent])
    except ValueError:
        return False
    return os.path.normcase(common) == os.path.normcase(parent)


def _device_hit(seg: str) -> bool:
    """段是否命中 Windows 设备名（先切掉流名/扩展名，再大写比较）。

    ``CON:stream`` 的设备名在 ``:`` 之前，``CON.txt`` 的在 ``.`` 之前，两个都要切，
    否则设备名会被「流名/扩展名」挡在 set 之外，误报成 ``ALT_DATA_STREAM``。
    """
    stem = seg.split(":", 1)[0].split(".", 1)[0].rstrip(" .").upper()
    return stem in _DEVICE_NAMES


def _step6(candidate: str) -> Optional[str]:
    """STEP 4（语法门）：Windows 特殊形态。命中返回原因码，全过返回 None。

    顺序固定为「设备名 → 备用数据流 → 段尾空格/点」：``CON:stream`` 同时命中
    前两条，报更根本的设备名。
    """
    segs = _segments(candidate)
    if any(_device_hit(seg) for seg in segs):
        return DEVICE_NAME
    if any(":" in seg for seg in segs):
        return ALT_DATA_STREAM
    for seg in segs:
        if seg in (".", ".."):
            continue  # 自身/父目录引用不是「段尾点」，穿越与否由 STEP 3 负责
        if seg[-1] in (" ", "."):
            return TRAILING_DOT_OR_SPACE
    return None


def _check_root(root_text: str) -> Tuple[Optional[str], str]:
    """STEP 0：校验根目录。返回 ``(原因码或 None, realpath 根)``。

    ``stat`` 失败必须变成结构化码而不是异常：调用方（工具层）拿到的永远是
    三元组，不需要包 ``try``。成功时返回 ``realpath`` 后的根，供 STEP 4 拼路径——
    用 ``realpath`` 而不是 ``abspath``，是为了让「尚不存在的新文件」在 STEP 5 的
    ``realpath`` 结果与根前缀逐字符同形（Windows 8.3 短名 ``ADMINI~1`` 与长名
    ``Administrator`` 只差在已有目录上，未存在的叶子不会被解析成同一写法，
    否则会把根内路径误判成 ``LINK_ESCAPE``）。
    """
    if "\x00" in root_text:
        return ROOT_INVALID, ""
    try:
        root_abs = os.path.abspath(root_text)
    except (OSError, ValueError):
        return ROOT_INVALID, ""
    try:
        st = os.stat(root_abs)
    except FileNotFoundError:
        return ROOT_MISSING, ""
    except OSError:
        return ROOT_ERROR, ""
    if not stat.S_ISDIR(st.st_mode):
        return ROOT_NOT_DIR, ""
    return None, os.path.realpath(root_abs)


# ── 主入口 ────────────────────────────────────────────────────
def resolve_within(root, candidate) -> Tuple[bool, str, str]:
    """判定 ``candidate`` 解析后是否落在 ``root`` 内。

    参数：``root`` 为工作区根（str 或 PathLike）；``candidate`` 为待判定的
    候选路径（str 或 PathLike），可以是尚不存在的新文件路径。

    返回：``(ok, resolved, reason_code)``。``ok=False`` 时 ``resolved`` 可能是
    ``""``（尚算不出落点）或「本来会落到哪」的绝对路径（便于日志排查）。

    不抛异常：入参类型错误、根 ``stat`` 失败、``realpath`` 失败都转成原因码。
    不做任何写操作，只读。
    """
    # STEP 0：根目录前置校验（先于任何候选规则，避免拿无效根做比较）
    root_text = _as_text(root)
    if not root_text or not root_text.strip():
        return False, "", ROOT_INVALID
    root_code, root_real = _check_root(root_text)
    if root_code is not None:
        return False, "", root_code

    cand_text = _as_text(candidate)
    if not cand_text:
        return False, "", EMPTY
    if "\x00" in cand_text:
        return False, "", NUL_BYTE

    # STEP 1：绝对路径（单分隔符开头；`//`、`\\`、盘符留给 STEP 2 报更精确的码）
    if cand_text[0] in ("/", "\\") and not _UNC.match(cand_text):
        return False, "", ABSOLUTE

    # STEP 2：盘符 / UNC / 设备命名空间前缀
    if _DRIVE.match(cand_text) or _UNC.match(cand_text):
        return False, "", DRIVE_OR_UNC

    # STEP 1 兜底：平台认定为绝对、但上面两条都没覆盖的形式仍按绝对路径拒
    if os.path.isabs(cand_text):
        return False, "", ABSOLUTE

    # STEP 3：`..` 穿越（词法判定，不依赖路径是否存在）
    if _escapes_root(cand_text):
        return False, "", TRAVERSAL

    # STEP 4：Windows 特殊形态（语法门）。必须在规范化/realpath 之前：
    # 带冒号的段会被 ntpath 当成"盘符相对路径"，join/realpath 会丢掉前缀。
    reason = _step6(cand_text)
    if reason is not None:
        return False, "", reason

    # STEP 5：规范化（拼到 realpath 根上再 normpath），仍须在根内
    try:
        joined = os.path.normpath(os.path.join(root_real, cand_text))
    except (OSError, ValueError):
        return False, "", OUTSIDE_ROOT
    if not _within(joined, root_real):
        return False, joined, OUTSIDE_ROOT

    # STEP 6：realpath 复核（软链逃逸）。失败不静默放行，转结构化码。
    try:
        resolved = os.path.realpath(joined)
    except (OSError, ValueError):
        return False, "", RESOLVE_ERROR
    if not _within(resolved, root_real):
        return False, resolved, LINK_ESCAPE
    return True, resolved, OK


# ── 用户可见文本（只给 key 与兜底，正式词条在 i18n 文件外） ────
def message_key(code: str) -> str:
    """原因码对应的 i18n key；未知码归到 ``…reason.unknown``。"""
    return MESSAGE_PREFIX + (code if code in REASON_CODES else "unknown")


def describe(code: str, lang: str = "zh") -> str:
    """原因码的一句话说明（仅 zh/en 兜底，其余语种由 i18n 词条覆盖）。"""
    zh, en = _FALLBACK.get(code, ("未知原因", "unknown reason"))
    return en if str(lang).lower().startswith("en") else zh
