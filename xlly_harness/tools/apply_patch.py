# -*- coding: utf-8 -*-
"""精确补丁工具（2026-11-03）：标准 unified diff 的多文件/事务式应用。

为什么需要它
------------
现有 `edit_file` 是单点字符串替换：多文件、多 hunk、新建/删除文件要发很多次
工具调用，中途失败就会留下"改了一半"的仓库。行业里（git apply / Codex patch）
的补丁式编辑能一次表达整套改动，并且**语境不匹配就整体拒绝**。

本模块口径（交给模型的承诺）
----------------------------
· 输入标准 unified diff（`--- / +++ / @@ -l,s +l,s @@`，可多文件）；
· **严格语境匹配**：hunk 的上下文/删除行必须逐字匹配；任一 hunk 不匹配 →
  整份补丁拒绝，一个文件都不写（报出文件 + 第几个 hunk + 第一处不同的行号）；
· **事务性**：所有文件先在内存算出结果，全部校验通过才落盘；落盘中途异常 →
  回滚已写文件（恢复旧字节 / 删除新建文件），回滚失败会**明说**而不是吞掉；
· 路径安全：拒绝绝对路径与 `..` 越界（相对 root 解析后必须在 root 内）；
· 换行风格保持：CRLF 文件写回仍是 CRLF；混合换行文件**逐行保持**（不再把
  LF 行统一改写成 CRLF）；文件末尾有无换行也保持；
· `dry_run=true` 只预览（文件清单 + 增删行数），不动磁盘。

[2026-11-07 工具增强]
· 编码：读盘不再假定 UTF-8（此前 surrogateescape 读、UTF-8 严格写 —— 非 UTF-8
  文件必然在写回时失败）。现在先探测编码，按原编码回写；BOM 保留；无法安全
  往返（含非法字节）或疑似二进制时**明确拒绝**，绝不写回半坏文件。
· 幂等：同一份补丁应用第二次会报「[无变化] 已应用过」，而不是含糊的
  「成功」或「语境不匹配」；多文件里已应用的文件会被跳过、其余照常应用。
· 头部路径：支持 `diff -u` 常见的「路径<TAB>时间戳」与 git 的引号转义路径。
· 写保护链：与 `write_file` **共用** `files._boundary`（永久禁区 / deny_roots /
  工作区外策略）与 `_file_reads`（新鲜度台账、同一个 FILES_FRESHNESS_GUARD
  开关）。补丁侧不再有第二套判断；补丁落盘后紧接着 `write_file` 不会被误判成
  「本次会话还没读过」，补丁校验失败也不会留下假「已读」基线。
"""
from __future__ import annotations

import collections
import os
import re
import tempfile

from .read_lines import decode_text_bytes, encode_text_bytes
from .registry import tool

MAX_PATCH_CHARS = 400_000


class PatchError(Exception):
    """补丁解析/应用失败（消息面向模型，要能照着改）。"""


_GIT_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _unquote_git(s):
    """还原 git 引号路径里的转义（\\" \\\\ \\t \\n 与八进制字节）。"""
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch != "\\" or i + 1 >= len(s):
            out.append(ch)
            i += 1
            continue
        nx = s[i + 1]
        if nx in _GIT_ESCAPES:
            out.append(_GIT_ESCAPES[nx])
            i += 2
            continue
        if nx in "01234567":
            j = i + 1
            val = ""
            while j < len(s) and len(val) < 3 and s[j] in "01234567":
                val += s[j]
                j += 1
            out.append(chr(int(val, 8)))
            i = j
            continue
        out.append(nx)
        i += 2
    return "".join(out)


def _clean_path(p):
    """从 `---`/`+++` 行取路径：去时间戳、去引号转义、去 a/ b/ 前缀。"""
    s = str(p or "").strip()
    if "\t" in s:
        s = s.split("\t", 1)[0].strip()
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        s = _unquote_git(s[1:-1])
    if s in ("/dev/null", "dev/null"):
        return ""
    for pre in ("a/", "b/"):
        if s.startswith(pre):
            s = s[2:]
            break
    return s.strip()


def _safe_path(base, rel):
    rel = str(rel or "").strip().replace("\\", "/")
    if not rel or rel in ("/dev/null",):
        raise PatchError("补丁里出现空路径")
    if (os.path.isabs(rel) or rel.startswith(("/", "\\"))
            or (len(rel) > 1 and rel[1] == ":")):
        raise PatchError("拒绝绝对路径：%s（补丁路径必须是相对路径）" % rel)
    parts = [x for x in rel.split("/") if x not in ("", ".")]
    if any(x == ".." for x in parts):
        raise PatchError("拒绝越界路径：%s（不允许 ..）" % rel)
    full = os.path.realpath(os.path.join(base, *parts))
    b = os.path.realpath(base)
    try:
        if os.path.commonpath([b, full]) != b:
            raise PatchError("拒绝越界路径：%s（解析后不在根目录内）" % rel)
    except ValueError:
        raise PatchError("拒绝越界路径：%s" % rel) from None
    return full, "/".join(parts)


# ── 与 write_file 共用写保护链（禁止各写一套） ─────────────
def _boundary_guard(full, rel):
    """路径裁决：直接调用 files._boundary —— write_file 用的就是它。

    `.git/`、`.xlly-key/`、`secrets.toml`、`auto_approve.log` 这些永久禁区
    必须与 write_file 同口径硬拒；这里绝不另写一套正则。
    """
    from .files import _boundary
    denied = _boundary(full, op="write")
    if denied:
        msg = denied[4:].strip() if denied.startswith("[错误] ") else denied
        raise PatchError("%s：%s（与 write_file 同一判定；整份补丁未写任何文件）"
                         % (rel, msg))


def _note_read(full):
    from . import _file_reads
    _file_reads.note_read(full)


def _forget_read(full):
    from . import _file_reads
    _file_reads.forget(full)


def _fresh_guard(full, rel):
    """写前复核：与 write_file 同一条新鲜度判定（同一个配置开关、同一台账）。

    `_prepare` 已经读过盘上当前内容并登记为基线，所以这里只在「校验完到落盘前
    又被外部改过」时才拒绝 —— 与 write_file 的 expect_stat 复核语义一致。
    """
    from .. import config
    if not getattr(config, "FILES_FRESHNESS_GUARD", False):
        return
    from . import _file_reads
    ok, why = _file_reads.check_fresh(full)
    if not ok:
        raise PatchError(
            "%s：%s。请先用 read_file 读出该文件当前内容，确认之后再改写 —— "
            "否则会把别人的改动直接覆盖掉（与 write_file 同一新鲜度判定）"
            % (rel, why))


_HUNK_RE = None


def _hunk_header(line):
    import re as _re
    global _HUNK_RE
    if _HUNK_RE is None:
        _HUNK_RE = _re.compile(
            r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
    return _HUNK_RE.match(line)


def parse_patch(text):
    """标准 unified diff -> [{"path","kind","hunks":[{"old_start","lines"}]}]。

    kind ∈ modify / create / delete；行序保持补丁顺序（应用按此顺序）。
    解析失败抛 PatchError（带行号），不做"猜格式"。
    """
    s = str(text or "")
    if not s.strip():
        raise PatchError("补丁为空")
    if len(s) > MAX_PATCH_CHARS:
        raise PatchError("补丁过大（%d 字符 > %d）" % (len(s), MAX_PATCH_CHARS))
    raw = s.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    files = []
    cur = None
    i = 0
    while i < len(raw):
        line = raw[i]
        if line.startswith("diff --git "):
            i += 1
            continue
        if line.startswith("--- "):
            if i + 1 >= len(raw) or not raw[i + 1].startswith("+++ "):
                raise PatchError("第 %d 行：`---` 后缺少 `+++`" % (i + 1))
            old_p = _clean_path(line[4:])
            new_p = _clean_path(raw[i + 1][4:])
            if not old_p and not new_p:
                raise PatchError("第 %d 行：`---`/`+++` 都是 /dev/null" % (i + 1))
            path = new_p or old_p
            kind = "modify"
            if not old_p:
                kind = "create"
            elif not new_p:
                kind = "delete"
            cur = {"path": path, "kind": kind, "hunks": []}
            files.append(cur)
            i += 2
            continue
        m = _hunk_header(line) if line.startswith("@@ ") else None
        if m:
            if cur is None:
                raise PatchError("第 %d 行：hunk 出现在文件头之前" % (i + 1))
            old_start = int(m.group(1))
            old_count = int(m.group(2) or 1)
            new_count = int(m.group(4) or 1)
            body = []
            i += 1
            while i < len(raw):
                b = raw[i]
                if b.startswith(("--- ", "@@ ", "diff --git ")):
                    break
                if b.startswith("\\"):
                    i += 1
                    continue
                if b == "":
                    # 补丁末尾/文件间空行：不当作上下文行
                    i += 1
                    continue
                op = b[0]
                if op not in (" ", "-", "+"):
                    raise PatchError("第 %d 行：hunk 行必须以 空格/-/+ 开头"
                                     "（收到 %r）" % (i + 1, b[:20]))
                body.append((op, b[1:]))
                i += 1
            old_n = sum(1 for op, _ in body if op in (" ", "-"))
            new_n = sum(1 for op, _ in body if op in (" ", "+"))
            if (old_count or new_count) and (old_n, new_n) != (old_count, new_count):
                raise PatchError(
                    "第 %d 行 hunk 计数不符：头写 -%d +%d，实际 -%d +%d"
                    % (i, old_count, new_count, old_n, new_n))
            cur["hunks"].append({"old_start": old_start, "old_count": old_count,
                                 "new_count": new_count, "lines": body})
            continue
        # 其它行（如 index/--- 之外的元信息）忽略
        i += 1
    if not files:
        raise PatchError("没有解析到任何文件块（需要 ---/+++ 头）")
    for f in files:
        if f["kind"] == "create" and not f["hunks"]:
            raise PatchError("%s：新建文件的补丁缺少 hunk" % f["path"])
        if not f["hunks"]:
            raise PatchError("%s：没有任何 hunk" % f["path"])
    return files


# ── 内容切分 / 逐行换行保持 ──────────────────────────
def _split_content(content):
    """(lines, endings, final_newline, style) —— lines 不含换行符。

    endings[i] 是第 i 行**自己的**换行串（"\\r\\n" / "\\n" / "\\r" / ""）；
    混合换行文件据此逐行保真，不再按"整份文件一个 style"重写。
    """
    if not content:
        return [], [], False, "\n"
    parts = re.split(r"\r\n|\r|\n", content)
    seps = re.findall(r"\r\n|\r|\n", content)
    if parts and parts[-1] == "":
        lines, endings = parts[:-1], seps
    else:
        lines, endings = parts, seps + [""]
    crlf = content.count("\r\n")
    lf = content.count("\n") - crlf
    cr = content.count("\r") - crlf
    if crlf >= max(lf, cr) and crlf:
        style = "\r\n"
    elif lf >= cr:
        style = "\n"
    else:
        style = "\r"
    final_nl = content.endswith(("\n", "\r"))
    return lines, endings, final_nl, style


def _mismatch(path, idx, pos, got, old_lines):
    k = 0
    while k < min(len(got), len(old_lines)) and got[k] == old_lines[k]:
        k += 1
    exp = old_lines[k] if k < len(old_lines) else "（无）"
    act = got[k] if k < len(got) else "（无）"
    return ("%s 第 %d 个 hunk：语境不匹配（文件第 %d 行；期望 %r，实际 %r）；"
            "整份补丁已拒绝，未写任何文件"
            % (path, idx, pos + k + 1, exp[:80], act[:80]))


def _post_image(hunks, style):
    """create 补丁的"结果态"：取全部上下文/新增行（不叠加到已有内容上）。

    新建补丁用 @@ -0,0 表示"从空文件开始"；目标若已存在，绝不能把新内容
    插到旧内容前面（那会变成旧+新两份）。
    """
    lines, ends = [], []
    for h in hunks:
        for op, text in h["lines"]:
            if op in (" ", "+"):
                lines.append(text)
                ends.append(style)
    return lines, ends


def _apply_hunks(lines, endings, hunks, path, style):
    """严格按 hunk 顺序应用；返回 (new_lines, new_endings)。不匹配抛 PatchError。"""
    out = list(lines)
    out_ends = list(endings)
    offset = 0
    for idx, h in enumerate(hunks, 1):
        old_lines = [t for op, t in h["lines"] if op in (" ", "-")]
        pos = (h["old_start"] - 1 if h["old_start"] > 0 else 0) + offset
        if pos < 0 or pos + len(old_lines) > len(out):
            raise PatchError(
                "%s 第 %d 个 hunk：位置越界（old_start=%d，文件 %d 行）"
                % (path, idx, h["old_start"], len(out)))
        got = out[pos:pos + len(old_lines)]
        if got != old_lines:
            raise PatchError(_mismatch(path, idx, pos, got, old_lines))
        region, region_ends = [], []
        ptr = 0
        deleted_ends = collections.deque()
        for op, text in h["lines"]:
            if op == " ":
                region.append(out[pos + ptr])
                region_ends.append(out_ends[pos + ptr])
                ptr += 1
            elif op == "-":
                deleted_ends.append(out_ends[pos + ptr])
                ptr += 1
            else:
                region.append(text)
                if deleted_ends:
                    region_ends.append(deleted_ends.popleft())
                elif region_ends:
                    region_ends.append(region_ends[-1])
                else:
                    region_ends.append(style)
        out[pos:pos + len(old_lines)] = region
        out_ends[pos:pos + len(old_lines)] = region_ends
        offset += len(region) - len(old_lines)
    return out, out_ends


def _already_applied(lines, hunks):
    """补丁的「结果态」是否已在文件里（用于幂等：第二次应用报无变化）。

    判据：每个 hunk 的新行区间都与文件的对应位置一致，且原区间**不是**补丁
    期望的旧内容（否则说明还没应用）。
    """
    offset = 0
    for h in hunks:
        old_lines = [t for op, t in h["lines"] if op in (" ", "-")]
        new_lines = [t for op, t in h["lines"] if op in (" ", "+")]
        pos = (h["old_start"] - 1 if h["old_start"] > 0 else 0) + offset
        if pos < 0 or pos + len(new_lines) > len(lines):
            return False
        if lines[pos:pos + len(new_lines)] != new_lines:
            return False
        if (old_lines and lines[pos:pos + len(old_lines)] == old_lines
                and new_lines != old_lines):
            return False
        offset += len(new_lines) - len(old_lines)
    return True


def _join(new_lines, new_ends, final_nl, style, kind, old):
    if kind == "delete" or not new_lines:
        return ""
    body = "".join(line + end for line, end in zip(new_lines, new_ends))
    if final_nl or (kind == "create" and not old):
        if not body.endswith(("\n", "\r")):
            body += style
    else:
        while body and body.endswith(("\n", "\r")):
            body = body[:-1]
    return body


# ── 校验 / 落盘 ─────────────────────────────────────
def _read_old(full, rel):
    """读旧文件并解码；二进制/不可往返编码直接拒绝（返回 (text, raw, meta)）。"""
    with open(full, "rb") as fh:
        raw = fh.read()
    text, meta = decode_text_bytes(raw, rel)
    if text is None:
        raise PatchError("%s：疑似二进制文件（%d 字节，含 NUL），拒绝按文本打补丁"
                         % (rel, len(raw)))
    if meta.get("lossy"):
        raise PatchError(
            "%s：编码无法安全往返（%d 个非法字节）；为避免写回丢数据已拒绝，"
            "请先把文件转成 UTF-8/GB18030 再打补丁"
            % (rel, int(meta.get("bad") or 0)))
    return text, raw, meta


def _empty_meta():
    return {"codec": "utf-8", "bom": 0, "lossy": False, "bad": 0, "notes": []}


def _prepare(files, root, register=False):
    """校验并算出每个文件的最终内容；返回 changes 列表（不写盘）。

    register=True（真正应用前）时，把刚读到的盘上内容登记进 `_file_reads`
    台账 —— 与 write_file 共用同一份「本次会话读过什么」记录：
      · 正向：补丁落盘后紧接着 write_file，不会被误判成「本次会话还没读过」；
      · 反向：校验途中任一文件失败，本次新登记的记录会被撤回，不留假基线。
    """
    base = os.path.abspath(root or os.getcwd())
    changes = []
    fresh = []
    from . import _file_reads
    try:
        for f in files:
            full, rel = _safe_path(base, f["path"])
            _boundary_guard(full, rel)
            exists = os.path.isfile(full)
            if not exists and f["kind"] == "delete":
                changes.append({"path": rel, "full": full, "kind": "delete",
                                "old": "", "old_bytes": b"", "new": "",
                                "exists_before": False, "noop": True,
                                "meta": _empty_meta(), "hunks": len(f["hunks"])})
                continue
            if not exists and f["kind"] != "create":
                raise PatchError("%s：文件不存在，但补丁不是新建" % rel)
            if exists:
                old, old_bytes, meta = _read_old(full, rel)
                if register:
                    if _file_reads.snapshot_of(full) is None:
                        fresh.append(full)
                    _note_read(full)
            else:
                old, old_bytes, meta = "", b"", _empty_meta()
            lines, ends, final_nl, style = _split_content(old)
            if f["kind"] == "modify" and exists and _already_applied(lines, f["hunks"]):
                changes.append({"path": rel, "full": full, "kind": "modify",
                                "old": old, "old_bytes": old_bytes, "new": old,
                                "exists_before": True, "noop": True,
                                "meta": meta, "hunks": len(f["hunks"])})
                continue
            new_lines, new_ends = (_post_image(f["hunks"], style)
                                   if f["kind"] == "create"
                                   else _apply_hunks(lines, ends, f["hunks"], rel, style))
            if f["kind"] == "delete" and new_lines:
                raise PatchError("%s：删除补丁没有删完（还剩 %d 行）"
                                 % (rel, len(new_lines)))
            new_content = _join(new_lines, new_ends, final_nl, style,
                                f["kind"], old)
            noop = bool(exists and f["kind"] != "delete" and new_content == old)
            if f["kind"] == "create" and exists and not noop:
                raise PatchError(
                    "%s：新建补丁的目标已存在且内容不同（拒绝覆盖）；"
                    "要改已有文件请用 modify 补丁（--- a/... +++ b/...）" % rel)
            changes.append({"path": rel, "full": full, "kind": f["kind"],
                            "old": old, "old_bytes": old_bytes,
                            "new": new_content, "exists_before": exists,
                            "noop": noop, "meta": meta,
                            "hunks": len(f["hunks"])})
        return changes
    except Exception:
        for p in fresh:
            _forget_read(p)
        raise


def preview(files, root=None, register=False):
    changes = _prepare(files, root, register=register)
    add = dele = 0
    for f in files:
        for h in f["hunks"]:
            add += sum(1 for op, _ in h["lines"] if op == "+")
            dele += sum(1 for op, _ in h["lines"] if op == "-")
    return changes, add, dele


def _atomic_write_bytes(path, data):
    """tmp + fsync + replace 的字节原子写；返回 (ok, why)。

    这里不用 utils.io.save_text：它固定 UTF-8，无法把 GB18030/BOM/UTF-16 原样
    写回。语义（临时文件 + fsync + 原子替换）与 save_text 保持一致。
    """
    d = os.path.dirname(path) or "."
    tmp = None
    try:
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-ap-", dir=d)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
        return True, ""
    except OSError as e:
        return False, "%s: %s" % (type(e).__name__, e)
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                # 允许失败：临时文件清理失败不影响主流程，残留物前缀可识别
                pass


def _rollback(written):
    """回滚已写文件，返回失败清单（空 = 全部恢复成功）。

    回滚后同步刷新 `_file_reads` 台账：恢复成旧字节 → 重新登记；删掉新建文件
    → 丢弃记录。否则下一条 write_file 会拿到一份对不上盘面的签名。
    """
    fails = []
    for c in reversed(written):
        if c["kind"] == "delete":
            ok, why = _atomic_write_bytes(c["full"], c["old_bytes"])
            if not ok:
                fails.append("%s 恢复失败：%s" % (c["path"], why))
            else:
                _forget_read(c["full"])
                _note_read(c["full"])
        elif not c["exists_before"]:
            try:
                os.remove(c["full"])
            except FileNotFoundError:
                _forget_read(c["full"])
                continue
            except OSError as e:
                fails.append("%s 删除失败：%s" % (c["path"], e))
            else:
                _forget_read(c["full"])
        else:
            ok, why = _atomic_write_bytes(c["full"], c["old_bytes"])
            if not ok:
                fails.append("%s 恢复失败：%s" % (c["path"], why))
            else:
                _forget_read(c["full"])
                _note_read(c["full"])
    return fails


def _apply_changes(changes):
    written = []
    try:
        for c in changes:
            if c.get("noop"):
                continue
            if c["kind"] == "delete":
                try:
                    os.remove(c["full"])
                except FileNotFoundError:
                    c["noop"] = True
                    _forget_read(c["full"])
                    continue
                _forget_read(c["full"])
                written.append(c)
            else:
                if c["exists_before"]:
                    _fresh_guard(c["full"], c["path"])
                data = encode_text_bytes(c["new"], c["meta"])
                ok, why = _atomic_write_bytes(c["full"], data)
                if not ok:
                    raise PatchError("%s 写入失败：%s" % (c["path"], why))
                # 与 write_file 写后动作一致：旧签名作废，新内容登记成基线
                _forget_read(c["full"])
                _note_read(c["full"])
                written.append(c)
    except (OSError, ValueError, PatchError) as e:
        fails = _rollback(written)
        if fails:
            raise PatchError("应用失败（%s）；随后回滚也有 %d 个文件失败：%s"
                             % (e, len(fails), "；".join(fails))) from None
        raise PatchError("应用失败，已回滚已写文件：%s" % e) from None


def apply_patch(patch_text, dry_run=False, root=None):
    """应用补丁。返回面向模型的字符串（成功/无变化/预览/失败四类），永不半套应用。"""
    files = parse_patch(patch_text)
    # 真正应用才登记「读过」；dry_run 只是预览，不在新鲜度台账里留假基线。
    changes, add, dele = preview(files, root, register=not dry_run)
    if dry_run:
        return ("[预览] 将改动 %d 个文件（+%d / -%d 行，未落盘；"
                "确认后传 dry_run=false）：\n%s"
                % (len(changes), add, dele,
                   "\n".join("  - " + x for x in
                             ["%s %s" % (c["kind"], c["path"])
                              for c in changes])))
    applied = [c for c in changes if not c.get("noop")]
    if not applied:
        return ("[无变化] 补丁已应用过：%d 个文件内容已是补丁结果，未写盘：\n%s"
                % (len(changes),
                   "\n".join("  - %s %s（已应用，无变化）"
                             % (c["kind"], c["path"]) for c in changes)))
    _apply_changes(applied)
    listed = "\n".join(
        "  - %s %s%s" % (c["kind"], c["path"],
                        "（已应用，无变化）" if c.get("noop") else "")
        for c in changes)
    return ("[ok] 已应用补丁：%d 个文件（+%d / -%d 行）\n%s"
            % (len(applied), add, dele, listed))


@tool("apply_patch",
      "用标准 unified diff（---/+++/@@）一次精确修改多个文件/新建/删除。"
      "严格语境匹配：任一 hunk 的上下文/删除行对不上就整份拒绝、一个文件都不写；"
      "落盘中途失败会回滚已写文件；同一补丁重复应用会报「无变化」而不是假成功；"
      "保留原文件编码（UTF-8/GBK/BOM）与逐行换行风格。默认直接应用；不确定时传"
      "dry_run=true 预览（返回文件清单与增删行数）。路径必须是相对路径，不允许 .. 越界。",
      {"patch": {"type": "string"},
       "dry_run": {"type": "boolean"},
       "root": {"type": "string"}},
      ["patch"])
def _apply_patch_tool(patch, dry_run=False, root=""):
    try:
        return apply_patch(patch, dry_run=bool(dry_run),
                           root=str(root or "") or None)
    except PatchError as e:
        return "[错误] [补丁失败] %s" % e
    except Exception as e:                                   # noqa: BLE001
        return "[错误] [补丁异常] %s: %s" % (type(e).__name__, e)
