import os
import shutil
import tempfile

from .. import config
from . import _file_reads
from .file_diff import unified
from .registry import tool
from .shell import abs_path
from ..quiet import note as _qnote


@tool("read_file",
      "读取文本文件。offset / limit 都是【行】—— offset 从 0 开始，"
      "默认返回前 2000 行。要看第 100 行往后就传 offset=99。",
      {"path": {"type": "string", "description": "文件路径"},
       "offset": {"type": "integer",
                  "description": "起始行号，0 起（第 100 行传 99）"},
       "limit": {"type": "integer",
                 "description": "读取多少行，默认 2000"}}, ["path"])
def _read(path, offset=0, limit=2000):
    try:
        p = abs_path(path)
        denied = _boundary(p, op="read")
        if denied:
            return denied
        # [2026-10-22] 原来这里是 f.read()[offset:offset+limit]：按字符切。
        # 传 offset=1 想跳过第一行，实际只跳过了第一个字符（实测拿到
        # "mport os"）。改成按行，并用 islice 流式跳过，不整体读进内存。
        import itertools
        try:
            _start = max(0, int(offset))
        except (TypeError, ValueError):
            _start = 0
        try:
            _count = max(1, int(limit))
        except (TypeError, ValueError):
            _count = 2000
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            out = "".join(itertools.islice(f, _start, _start + _count)) or "(空)"
        # [0.28] 读取成功才登记「这份内容我见过」——写前的 freshness 校验拿它
        # 当基线。读失败（不存在 / 没权限）绝不能算读过，否则一次失败就会把
        # 后面的覆盖写放行。
        _file_reads.note_read(p)
        return out
    except Exception as e:
        return f"[错误] {e}"


# ── 0.28 写保护：diff 预览 + 用户确认 + 防误覆盖 ─────────────────────
# 背景：write_file / edit_file 是覆盖语义，而模型上下文里那份内容可能是很多轮
# 以前读的。真实事故：用户手工改了源码，模型照着旧内容覆盖，改动被静默抹掉。
# 三层防护，逐层降级，**任何一层都不许把无人值守的自动化卡死**：
#   1) freshness —— 读过之后没被外部改过，才允许覆盖（FILES_FRESHNESS_GUARD）
#   2) diff 预览 + 用户确认（FILES_DIFF_PREVIEW，且必须存在交互通道）
#   3) 工作区外的目标写前留 .bak（FILES_BACKUP；工作区内靠回合快照兜底）
_CONFIRM_TIMEOUT = 60    # 写前确认最多等 60s：刻意比 ask_user 默认的 180s 短，
#                          用户没在看的时候不该让一轮对话白白挂满三分钟。
_DIFF_LIMIT = 4000       # 进提问框的 diff 截断长度，超长 diff 会把问题淹掉
_BAK_TAG = "0.46.0"      # 备份名后缀：<name>.bak-<此tag>-1 / -2 ...（跟版本号走）
_BAK_DONE = set()        # 本会话已留过 .bak 的路径（同一条路径只留一份）
# 用户回这些词 = 明确否决。中文用包含匹配（"先取消吧"也算），英文/单字母必须
# 全等 —— 用包含匹配的话 "confirm" 里的 "n" 会把「确认」判成「取消」。
_CANCEL_WORDS = ("取消", "不要", "别写", "放弃", "退回", "撤销", "停止")
_CANCEL_EXACT = {"no", "n", "cancel", "stop", "abort", "2"}


def _has_ask_channel():
    """当前有没有交互通道（前端在不在）。

    判据与 ask_tools.ask_raw 内部完全一致：HOOK["fn"] 为空时 ask_raw 立刻回
    ("no_channel", None)。这里提前判一次，是为了在无人值守时连 diff 都不必算、
    更不会去碰提问逻辑 —— 后台 / 定时任务 / MCP 里写文件必须和以前一样畅通。
    """
    try:
        from . import ask_tools
        return bool(getattr(ask_tools, "HOOK", {}).get("fn"))
    except Exception:
        return False


def _workspace():
    """当前工作区：优先 STATE["cwd"]（agent 认定的工作目录），退化到进程 cwd。"""
    try:
        from ..state import STATE
        c = STATE.get("cwd")
        if c:
            return os.path.abspath(c)
    except Exception as _e:
        _qnote(_e, "tools/files.py:68")
    return os.path.abspath(os.getcwd())


def _boundary(p, op="write"):
    """工作区边界裁决（满分计划 D4.2）：硬拒绝一律拦住，其余交给确认流程。

    接入 safety/workspace.resolve —— 所有文件工具的唯一路径裁决入口：
      · 永久禁区（.git/.xlly-key/secrets.toml/auto_approve）与 deny_roots：
        无论是否有通道都硬拒，任何配置不能打开；
      · 工作区外（confirm 判定）：**放行到后续确认流程**——
        有通道时由 _confirm_write 的 diff+确认决定写否（用户同意才写、
        拒绝则中止）；无通道（后台/定时/MCP）保持既有放行语义（自动化
        不被卡死），但写前仍会按 _should_backup 留 .bak。
      · outside_workspace=deny 时：区外写/读都硬拒（fail-closed）。

    返回 "" 表示放行；返回非空字符串 = 拒绝理由（原样回给模型）。
    """
    try:
        from ..safety import workspace as _ws
        verdict, reason = _ws.resolve(p, op=op)
        if verdict == "allow":
            return ""
        # deny（禁区 / deny_roots / deny 模式）：硬拒，无人值守也不能打开。
        if verdict == "deny":
            return "[错误] 越界拒绝：%s" % reason
        # confirm（工作区外，默认模式）：放行 —— 由 _confirm_write / 备份
        # 流程决定是否落盘；这是项目既有「确认后可写区外」语义的保留。
        return ""
    except Exception as _e:
        # fail-closed：边界模块自身异常时拒绝，绝不放行。
        _qnote(_e, "tools/files.py:_boundary")
        return "[错误] 越界拒绝：工作区边界判定失败（fail-closed）"


def _in_workspace(p):
    """目标是否在工作区内（越界口径与 agent/turn_snapshot._safe_target 一致）。"""
    ws = _workspace()
    try:
        return os.path.commonpath([ws, os.path.abspath(p)]) == ws
    except Exception:
        # Windows 跨盘 commonpath 会抛 ValueError -> 视为工作区外
        # （宁可多留一份备份，也不要漏掉一个真的在区外的目标）。
        return False


def _should_backup(p):
    """要不要在写前留 .bak。

    **工作区内的文件不归这里管**：agent/turn_snapshot.py 每轮已经把它们的
    改动前状态快照进 ROOT_DIR/_snapshots，回滚走 restore_turn。再复制一份
    .bak 只会往用户的目录里丢垃圾，收益为零。
    只有工作区外的目标（也就是 _safe_target 会直接丢弃、没有快照可回滚的
    那些路径）才在这里兜一层底。
    """
    return bool(getattr(config, "FILES_BACKUP", False)) and not _in_workspace(p)


def _backup_once(p):
    """给工作区外的目标留一份 .bak，返回备份路径；失败或已留过返回 ""。

    「一次性」：同一条路径本会话只留第一份。第一份是**被改坏之前**的原始
    内容，回滚价值最高；每写一次复制一份只会刷屏，第 N 份也早已没有意义。
    已存在的备份绝不覆盖（n 递增找空位）；备份失败只是少一层保险，不影响写。
    """
    key = os.path.normcase(os.path.abspath(p))
    if key in _BAK_DONE:
        return ""
    cand = ""
    for n in range(1, 100):
        probe = "%s.bak-%s-%d" % (p, _BAK_TAG, n)
        if not os.path.exists(probe):
            cand = probe
            break
    if not cand:
        return ""
    try:
        shutil.copy2(p, cand)        # copy2 连 mtime 一起留，便于事后比对
        _BAK_DONE.add(key)
        return cand
    except Exception:
        return ""


def _stale_msg(action, p, why):
    """统一的「拒绝覆盖」话术。

    必须以 [错误] 开头：它在 registry.ERR_PREFIXES 里，agent 的连续失败闸门与
    学习统计才判得对；同时把「下一步该干什么」写清楚，模型才知道要重读而不是
    原样重试。
    """
    return (f"[错误] 拒绝{action} {p}：{why}。"
            "请先用 read_file 读出该文件当前内容，确认之后再改写 —— "
            "否则会把别人的改动直接覆盖掉。")


def _atomic_write(p, text, expect_stat=None, binary=False):
    """同目录临时文件 + fsync + os.replace，原子落地。

    [2026-10-10 新增] 修 TOCTOU：`_write` 原本是
        check_fresh(p)  →  open(p, "r")  →  open(p, "w") + write
    三个独立系统调用，中间没有任何锁，也没有 os.replace 的原子语义 ——
    外部进程在这个窗口里改一下文件，改动就被**静默覆盖**，
    而那正是这条护栏本来要防的形态（窗口从"几十轮对话"缩到毫秒级，但没消失）。
    另外直接 `open(p, "w")` 是**先截断再写**：写到一半断电/被杀，文件就成半截，
    旧内容也回不来。临时文件 + 原子替换两个问题一起解决。

    expect_stat：可选的 (mtime_ns, size)。替换前再复核一次盘上签名，不一致就
    abstain（把"刚被人改过"当成拒绝理由，而不是硬盖上去）。

    binary=True：text 按**原始字节**写入（用于"原样保留非 UTF-8 / 原始换行"的
    场景，见 _read_raw）；调用方传 bytes。**不编码、不改换行**。

    返回 (ok, why)：ok=False 时 why 说明原因，调用方应据此拒绝而不是改写。
    """
    d = os.path.dirname(p) or "."
    os.makedirs(d, exist_ok=True)
    tmp = None
    old_mode = None
    try:
        try:
            old_mode = os.stat(p).st_mode
        except Exception:
            old_mode = None
        # 用 tempfile.mkstemp：它生成的临时名以 ".tmp-" 开头，
        # 正好命中项目 .gitignore 的 `.tmp-*`，不会污染仓库。
        fd, tmp = tempfile.mkstemp(prefix=".tmp-write-", dir=d)
        # [2026-10-13 修·审计发现] 原来只有文本一条路（utf-8 + newline=""），
        # 而 append_file/edit_file 是"整份读回再写回"，读的那一步有损
        # （errors="replace" + 换行归一）→ 非 UTF-8 文件的字节被 U+FFFD 永久替换、
        # CRLF 全变 LF。现在给出字节通道，交给调用方按原始字节走。
        if binary:
            with os.fdopen(fd, "wb") as f:
                f.write(text if isinstance(text, (bytes, bytearray)) else bytes(text))
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception as _e:
                    _qnote(_e, "tools/files.py:167")
        else:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(text)
                f.flush()
                try:
                    os.fsync(f.fileno())      # 先让内容真正落盘，再换名
                except Exception as _e:
                    _qnote(_e, "tools/files.py:167")
        if old_mode is not None:
            try:
                os.chmod(tmp, old_mode)   # 别把可执行位/权限改掉
            except Exception as _e:
                _qnote(_e, "tools/files.py:172")
        if expect_stat is not None:
            try:
                _m, _s = _file_reads._stat_sig(p)
            except Exception:
                return False, "目标文件在写入前一刻变得不可读（可能被删除/改名）"
            if (_m, _s) != expect_stat:
                return False, "目标文件在本次写入期间被外部改动过"
        os.replace(tmp, p)                # 原子：要么全新内容，要么全新旧内容
        tmp = None
        # 目录项本身也要落盘，否则崩溃后可能看不到这次改名（POSIX 尽力而为）
        try:
            _dfd = os.open(d, os.O_RDONLY)
            try:
                os.fsync(_dfd)
            finally:
                os.close(_dfd)
        except Exception as _e:
            _qnote(_e, "tools/files.py:190")
        return True, ""
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)
    finally:
        if tmp:
            try:
                os.remove(tmp)            # 半截临时文件绝不留在地上
            except Exception as _e:
                _qnote(_e, "tools/files.py:199")


def _read_raw(p):
    """读一份文件的**原始字节与原样文本**，给"整份读回再写回"的路径用。

    [2026-10-13 修·审计发现] 原来 append_file / edit_file 用
        open(p, "r", encoding="utf-8", errors="replace")   # 默认 newline=None
    读回既有内容，再经 `_atomic_write`（utf-8 + newline=""）写回 —— 于是：
      · 非 UTF-8（GBK/二进制）内容被 **U+FFFD 永久替换**（旧字节不可恢复）；
      · 普通文本的 **CRLF 被归一成 LF**（每一行都变），写回时不再还原。
    两个都是静默的整份重写，比"写失败"更糟。这里改成按字节读、按字节写：
      · data    = 原始字节（原样写回的"真相"）
      · text    = data.decode("utf-8")（**不做换行归一**，\r\n 原样保留在字符串里）
      · crlf    = 是否本来就是 CRLF（追加时需要对齐行尾风格）
      · enc_ok  = 能不能安全地按 UTF-8 处理（False 时调用方必须走字节路径）
    返回 dict；文件不存在时 data=b""、text=""、enc_ok=True。
    """
    out = {"data": b"", "text": "", "crlf": False, "enc_ok": True, "exists": False}
    try:
        with open(p, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return out
    except Exception:
        out["enc_ok"] = False
        return out
    out["data"] = data
    out["exists"] = True
    out["crlf"] = b"\r\n" in data
    try:
        out["text"] = data.decode("utf-8")
    except UnicodeDecodeError:
        out["enc_ok"] = False
    return out


def _newline_for(text: str, content: str, crlf: bool) -> str:
    """追加前把行尾风格对齐（原文件 CRLF 就补 CRLF），避免混排。"""
    c = str(content or "")
    if not c:
        return c
    if crlf:
        # 先把已有的 \r\n 归一出来，再把裸 \n 补成 \r\n
        c = c.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    else:
        c = c.replace("\r\n", "\n").replace("\r", "\n")
    if text and not text.endswith(("\n", "\r")):
        c = ("\r\n" if crlf else "\n") + c
    return c


def _confirm_write(p, old, new, action):
    """写前把 unified diff 摆给用户，等一句确认。

    返回 "" 放行；返回非空字符串 = 拒绝（原样回给模型）。
    没有交互通道时**直接放行**：后台队列 / 定时任务 / MCP 里没有人可问，
    卡在这里等于把自动化打死（与 ask_user 自身「无人值守按最合理默认继续」
    的取舍一致）。
    """
    if not getattr(config, "FILES_DIFF_PREVIEW", False):
        return ""
    if not _has_ask_channel():
        return ""                    # 无人值守：连 diff 都不必算，照旧写
    d = unified(p, old, new)
    if not d:
        return ""                    # 内容没变，没什么可确认的
    if len(d) > _DIFF_LIMIT:
        d = d[:_DIFF_LIMIT] + "\n…（diff 过长，已截断）"
    q = "即将%s %s，改动如下：\n\n%s\n\n确认写入？" % (action, p, d)
    try:
        from .ask_tools import ask_raw
        state, ans = ask_raw(q, ["确认写入", "取消"], True, _CONFIRM_TIMEOUT)
    except Exception:
        return ""                    # 提问层出问题不该变成新的故障点（fail-open）
    if state in ("no_channel", "timeout", "empty", "unanswered"):
        # no_channel / unanswered：通道中途消失或提问作废，等同无人值守；
        # timeout / empty：问了但没人答（或明确交空），按最合理默认继续（不阻塞自动化）。
        return ""
    text = str(ans or "").strip()
    if text.lower() in _CANCEL_EXACT or any(w in text for w in _CANCEL_WORDS):
        return "[已取消] 用户取消了写入"
    try:
        from .ask_tools import resolve_choice
        kind, val = resolve_choice(text, ["确认写入", "取消"])
        if kind == "choice" and val == "取消":
            return "[已取消] 用户取消了写入"
    except Exception as _e:
        _qnote(_e, "tools/files.py:238")
    return ""


@tool("write_file", "覆盖写入文件。",
      {"path": {"type": "string"}, "content": {"type": "string"}},
      ["path", "content"])
def _write(path, content):
    try:
        p = abs_path(path)
        denied = _boundary(p, op="write")
        if denied:
            return denied
        exists = os.path.isfile(p)
        if exists and getattr(config, "FILES_FRESHNESS_GUARD", False):
            ok, why = _file_reads.check_fresh(p)
            if not ok:
                return _stale_msg("覆盖", p, why)
        if exists:
            # 旧侧内容取盘上当前值；读失败退化成空串 —— 最坏只是 diff 不够准，
            # 不该因此阻断写入（写保护不能变成新的故障点）。
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    old = f.read()
            except Exception:
                old = ""
            denied = _confirm_write(p, old, content, "写入")
            if denied:
                return denied
        backup = _backup_once(p) if (exists and _should_backup(p)) else ""
        # [2026-10-10] 原子落地：临时文件 + fsync + os.replace。
        # 替换前复核盘上签名，把"刚被外部改过"当拒绝理由而不是硬盖上去。
        _exp = None
        if exists:
            try:
                _exp = _file_reads._stat_sig(p)
            except Exception:
                _exp = None
        okw, whyw = _atomic_write(p, content, expect_stat=_exp)
        if not okw:
            return _stale_msg("覆盖", p, whyw)
        # 写盘后：先 forget 掉写前那份旧签名，再把「我们刚写下去的内容」登记成
        # 新基线。只 forget 不 note_read 的话，紧接着的第二次写会被误判成
        # 「本次会话没读过」而拒绝 —— agent 刚写完的文件，内容它最清楚。
        _file_reads.forget(p)
        _file_reads.note_read(p)
        msg = f"已写入 {p}（{len(content)} 字符）"
        if backup:
            msg += f"（工作区外，已留备份 {os.path.basename(backup)}）"
        return msg
    except Exception as e:
        return f"[错误] {e}"


@tool("append_file", "追加到文件末尾。",
      {"path": {"type": "string"}, "content": {"type": "string"}},
      ["path", "content"])
def _append(path, content):
    try:
        p = abs_path(path)
        denied = _boundary(p, op="write")
        if denied:
            return denied
        exists = os.path.isfile(p)
        # [2026-10-10 修] append 此前是**唯一没有写保护**的写入路径：
        # 无新鲜度校验、无 diff 确认、无备份 —— 而它和 write_file 一样能改任意
        # 文件（实测 `decide("append_file", {"path": r"C:\Windows\...\hosts"})`
        # 直接 allow）。三条保护与 _write / _edit 对齐，避免"加固留一个缺口"。
        if exists and getattr(config, "FILES_FRESHNESS_GUARD", False):
            ok, why = _file_reads.check_fresh(p)
            if not ok:
                return _stale_msg("追加", p, why)
        if exists:
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    old = f.read()
            except Exception:
                old = ""
            # diff 看尾部：追加的语义就是"末尾多出这些行"，整份 diff 会淹没重点。
            denied = _confirm_write(p, old, old + str(content), "追加")
            if denied:
                return denied
        backup = _backup_once(p) if (exists and _should_backup(p)) else ""
        # [2026-10-10] 追加也走原子落地：旧实现 `open(p,"a")` 是"直接往目标上写"，
        # 中途失败会留下半截追加内容。现在整份读出来拼好再原子替换 ——
        # 超大文件（>16MB）不这么做：多一次全量读写的代价不值得，退回原行为。
        # [2026-10-13 修·审计发现] 小文件这条也必须走**字节**：原来读回用
        # errors="replace"（非 UTF-8 变 U+FFFD，不可恢复）、写回用 utf-8+newline=""
        # （CRLF 全变 LF）。现在按原始字节读、按原始字节写，行尾风格对齐后追加。
        try:
            _fsz = os.path.getsize(p) if exists else 0
        except Exception:
            _fsz = 0
        if _fsz <= (16 << 20):
            _exp = None
            if exists:
                try:
                    _exp = _file_reads._stat_sig(p)
                except Exception:
                    _exp = None
            _raw = _read_raw(p) if exists else {"data": b"", "text": "",
                                                "crlf": False, "enc_ok": True}
            if exists and not _raw.get("enc_ok", True):
                # 非 UTF-8 / 二进制：**绝不做文本往返**，直接按字节追加。
                # 这是唯一能保证"原来的字节一个都不动"的做法。
                okw, whyw = _atomic_write(p, _raw.get("data") or b"",
                                          expect_stat=_exp, binary=True)
                if not okw:
                    return _stale_msg("追加", p, whyw)
                try:
                    with open(p, "ab") as f:
                        f.write(str(content).encode("utf-8"))
                except Exception as e:
                    return f"[错误] {e}"
            else:
                _cur = _raw.get("text") or ""
                _add = _newline_for(_cur, str(content), bool(_raw.get("crlf")))
                okw, whyw = _atomic_write(p, _cur + _add, expect_stat=_exp)
                if not okw:
                    return _stale_msg("追加", p, whyw)
        else:
            with open(p, "a", encoding="utf-8") as f:
                f.write(content)
        # [0.28] 追加把「已知的那份内容」变成了历史：台账里的签名对不上盘上的
        # 现实了，留着只会让下一次覆盖写误判为「新鲜」。这里只 forget、不
        # note_read —— append 从没读过全文，模型对整份内容的了解仍是残缺的，
        # 下一次覆盖写理应让它重新 read_file。
        _file_reads.forget(p)
        msg = f"已追加 {p}"
        if backup:
            msg += f"（工作区外，已留备份 {os.path.basename(backup)}）"
        return msg
    except Exception as e:
        return f"[错误] {e}"


@tool("edit_file", "替换文件中首次出现的 old_text。",
      {"path": {"type": "string"}, "old_text": {"type": "string"},
       "new_text": {"type": "string"}}, ["path", "old_text", "new_text"])
def _edit(path, old_text, new_text):
    try:
        p = abs_path(path)
        denied = _boundary(p, op="write")
        if denied:
            return denied
        if os.path.isfile(p) and getattr(config, "FILES_FRESHNESS_GUARD", False):
            ok, why = _file_reads.check_fresh(p)
            if not ok:
                return _stale_msg("修改", p, why)
        # [2026-10-10] 读之前先取签名，替换时复核 —— 与 _write 同一套原子语义。
        _exp = None
        try:
            _exp = _file_reads._stat_sig(p)
        except Exception:
            _exp = None
        # [2026-10-13 修·审计发现] 原来是 utf-8 严格读 + `_atomic_write` 文本写：
        # 非 UTF-8 文件直接 UnicodeDecodeError（报"未找到要替换的内容"或异常），
        # CRLF 文件则被整份改成 LF。现在：文本能安全解码就走文本（换行原样保留），
        # 否则**按字节**做同样的一次替换，绝不重编码。
        _raw = _read_raw(p)
        _byte_mode = not _raw.get("enc_ok", True)
        _c_bytes = _raw.get("data") or b""
        _old_b = str(old_text).encode("utf-8")
        _new_b = str(new_text).encode("utf-8")
        if _byte_mode:
            if _old_b not in _c_bytes:
                return "[错误] 未找到要替换的内容（该文件不是 UTF-8，按字节匹配）"
            _new_bytes = _c_bytes.replace(_old_b, _new_b, 1)
            c = _c_bytes.decode("utf-8", errors="replace")
            newc = _new_bytes.decode("utf-8", errors="replace")
        else:
            c = _raw.get("text") or ""
            if str(old_text) not in c:
                return "[错误] 未找到要替换的内容"
            newc = c.replace(str(old_text), str(new_text), 1)
        denied = _confirm_write(p, c, newc, "修改")
        if denied:
            return denied
        backup = _backup_once(p) if _should_backup(p) else ""
        if _byte_mode:
            okw, whyw = _atomic_write(p, _new_bytes, expect_stat=_exp, binary=True)
        else:
            okw, whyw = _atomic_write(p, newc, expect_stat=_exp)
        if not okw:
            return _stale_msg("修改", p, whyw)
        _file_reads.forget(p)
        _file_reads.note_read(p)
        msg = f"已替换 {p}"
        if backup:
            msg += f"（工作区外，已留备份 {os.path.basename(backup)}）"
        return msg
    except Exception as e:
        return f"[错误] {e}"


@tool("list_dir", "列出目录。", {"path": {"type": "string"}}, [])
def _ls(path="."):
    try:
        p = abs_path(path)
        denied = _boundary(p, op="list")
        if denied:
            return denied
        items = sorted(os.listdir(p))
        return "\n".join(items) if items else "(空)"
    except Exception as e:
        return f"[错误] {e}"


# ── 代码/文本检索（2026-09-30 补的深度缺口）──
# 问题：read_file 只支持 offset/limit 盲翻页，项目里又没有专门的检索工具，
# 于是 agent 只能退回 `run_shell grep`——结果非结构化、上下文只能靠 head 猜、
# 还受 shell 引号转义影响（实测多次因引号写错而失败）。
# 查找是改代码时最高频的动作，给它一个正经工具。

@tool("search_files",
      "在目录里按正则检索文本，返回「文件:行号: 内容」，可按文件名通配过滤。"
      "glob 不带目录分隔符时只匹配文件名（如 *.py）；带分隔符时匹配相对路径"
      "（如 tools/*.py）。改代码前找定义/引用时优先用它，比 run_shell grep 稳"
      "（不受引号转义影响）。",
      {"pattern": {"type": "string"}, "path": {"type": "string"},
       "glob": {"type": "string"}, "limit": {"type": "integer"},
       "ignore_case": {"type": "boolean"}}, ["pattern"])
def _search(pattern, path=".", glob="*.py", limit=60, ignore_case=False):
    # [2026-11-07 修·评审实测] limit / ignore_case 原来在 schema 里声明成
    # string，非 _trusted 调用传 limit=100（整数）会被 argcheck 类型校验直接
    # 拒绝（"[参数类型]"），工具等于不可用。现在声明与真实参数类型一致；
    # 取值仍做宽松归一，老调用方传字符串（如 "5"）照样能用。
    import re
    pat = str(pattern)
    if not pat:
        return "[错误] 需要 pattern"
    lim = 60
    try:
        lim = max(1, min(int(limit), 300))
    except Exception as _e:
        _qnote(_e, "tools/files.py:423")
    if isinstance(ignore_case, bool):
        ic = ignore_case
    else:
        ic = str(ignore_case).strip().lower() in ("1", "true", "yes", "是")
    try:
        rx = re.compile(pat, re.IGNORECASE if ic else 0)
    except re.error as e:
        return f"[错误] 正则无效：{e}"
    import fnmatch
    root = abs_path(path)
    denied = _boundary(root, op="list")
    if denied:
        return denied
    if not os.path.isdir(root):
        return f"[错误] 不是目录：{root}"
    hits = []
    scanned = 0
    truncated = False
    skip = {"__pycache__", ".git", "node_modules", ".venv", "venv",
            "build", "dist", ".mypy_cache", ".pytest_cache"}
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x not in skip and not x.startswith(".")]
        # [2026-11-07 修·评审实测] 原来只拿 basename 去 fnmatch，`tools/*.py`
        # 这类带路径的写法永远 0 命中。现在：pattern 带目录分隔符时按**相对
        # 路径**（统一成 "/"）右锚定匹配（口径同 pathlib.Path.match：
        # `tools/*.py` 既命中 tools/x.py，也命中 a/tools/x.py）；不带分隔符时
        # 维持按 basename 匹配，旧行为不变。
        _sep_pat = ("/" in str(glob) or "\\" in str(glob)) if glob else False
        _pat = str(glob).replace("\\", "/")
        for fn in sorted(fs):
            if glob:
                rel_hit = os.path.relpath(os.path.join(d, fn), root)
                rel_hit = rel_hit.replace(os.sep, "/")
                if _sep_pat:
                    if not (fnmatch.fnmatch(rel_hit, _pat)
                            or fnmatch.fnmatch(rel_hit, "*" + _pat)):
                        continue
                elif not fnmatch.fnmatch(fn, glob):
                    continue
            fp = os.path.join(d, fn)
            scanned += 1
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    for lineno, line in enumerate(f, 1):
                        if rx.search(line):
                            rel = os.path.relpath(fp, root)
                            hits.append(f"{rel}:{lineno}: {line.rstrip()[:200]}")
                            if len(hits) >= lim:
                                truncated = True
                                break
            except OSError:
                continue
            if truncated:
                break
        if truncated:
            break
    if not hits:
        return f"没找到匹配（扫了 {scanned} 个文件，glob={glob}）"
    head = f"命中 {len(hits)} 条" + (f"（已达上限 {lim}，可能还有更多）"
                                   if truncated else "") + f"，扫描 {scanned} 文件："
    return head + "\n" + "\n".join(hits)
