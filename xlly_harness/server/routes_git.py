"""改动审查（**只读**）：`GET /v1/git/diff[?file=]`。

背景：TUI 里改完代码只有「工具卡里逐行 diff」，没有「这轮到底动了哪些文件」的
汇总，也没有逐文件拒绝的入口（见 `docs/design/ui/TUI-GAP-2026-10-26.md` G1）。

这里的边界写死：

  · **只读**：只跑 `git status` / `git diff` / `git diff --cached` 与
    `git rev-parse`；不提供 commit / checkout / stash / apply / 写文件的口子。
  · **工作区受限**：仓库根由 `git rev-parse --show-toplevel` 得出（当前 workspace
    cwd 在子目录时也能正确定位）；`file` 参数只接受仓库内相对路径，绝对路径、
    `..`、`-` 开头一律 400。
  · **如实降级**：不是 git 仓库、没有 git 可执行文件、超时，都返回可读原因，
    不抛异常、不假装成功。

拒绝（把某个文件恢复）**不在这里做**：TUI 走每轮快照 `turn_snapshot`，
没有快照就明确拒绝恢复 —— 不在只读路由里偷偷长出 `git checkout`。
"""
from __future__ import annotations

import os
import subprocess

from ..i18n import t as _ti18n

#: 单次 diff 的文本上限（超出截断并在响应里说明）。TUI 只先显示更少行，
#: 用户点「展开全部」时才用这份完整文本。
MAX_DIFF_CHARS = 400 * 1024
#: 未跟踪文件统计行数时最多读这么多字节，避免大文件把接口拖慢。
MAX_UNTRACKED_BYTES = 4 * 1024 * 1024


def _cwd(cwd: str = "") -> str:
    """仓库探测的起点：显式参数 > 服务端 STATE.cwd > 进程 cwd。"""
    if cwd:
        return os.path.abspath(str(cwd))
    try:
        from ..state import STATE
        c = STATE.get("cwd")
        if c:
            return os.path.abspath(str(c))
    except Exception:                                    # noqa: BLE001
        pass
    try:
        return os.path.abspath(os.getcwd())
    except OSError:
        return os.path.expanduser("~")


def _decode(raw) -> str:
    """git 输出解码：先 utf-8，再本地代码页/GBK，最后 replace（不吞字节）。"""
    if isinstance(raw, str):
        return raw
    if not raw:
        return ""
    for enc in ("utf-8", "mbcs", "gbk"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def _git(repo: str, args, timeout: float = 20.0):
    """跑一条只读 git 命令。返回 (ok, stdout, stderr)。

    显式带上 `-c core.quotepath=false`：中文路径否则会被转义成 `"a\\346..."`，
    界面里看到的文件名就和磁盘上的对不上。
    """
    cmd = ["git", "-C", repo, "-c", "core.quotepath=false"] + [str(a) for a in args]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        return False, "", _ti18n("git.err.no_executable")
    except subprocess.TimeoutExpired:
        return False, "", _ti18n("git.err.timeout", secs=timeout)
    except OSError as e:
        return False, "", _ti18n("git.err.spawn_failed", err=e)
    return p.returncode == 0, _decode(p.stdout), _decode(p.stderr)


def _repo_root(cwd: str = ""):
    """返回 (仓库根, 错误说明)。不是 git 仓库时 roots 为空、原因可读。"""
    start = _cwd(cwd)
    ok, out, err = _git(start, ["rev-parse", "--show-toplevel"], timeout=8.0)
    root = (out or "").strip()
    if ok and root and os.path.isdir(root):
        return os.path.abspath(root), ""
    return "", (err.strip() or _ti18n("git.err.not_a_repo_short"))


def _numstat_path(p: str) -> str:
    """`git diff --numstat` 的重命名写法 → 新路径（`a/{b => c}/d` / `a => b`）。"""
    p = p.strip().strip('"')
    if " => " not in p:
        return p
    if "{" in p and "}" in p:
        pre, rest = p.split("{", 1)
        inside, post = rest.split("}", 1)
        try:
            _old, new = inside.split(" => ", 1)
        except ValueError:
            return p
        return pre + new + post
    return p.split(" => ", 1)[1]


def _numstat(repo: str, cached: bool) -> dict:
    """路径 → (adds, dels, binary)。二进制文件 numstat 是 `-\t-`。"""
    args = ["diff", "--numstat"] + (["--cached"] if cached else [])
    ok, out, _err = _git(repo, args)
    if not ok:
        return {}
    res = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        a, d, p = parts[0], parts[1], "\t".join(parts[2:])
        p = _numstat_path(p)
        try:
            adds = int(a)
            dels = int(d)
            binary = False
        except ValueError:
            adds, dels, binary = 0, 0, True
        old = res.get(p)
        if old:
            adds += old[0]
            dels += old[1]
            binary = binary or old[2]
        res[p] = (adds, dels, binary)
    return res


def _count_lines(path: str) -> int:
    """未跟踪文件的行数（有上限）。读不到返回 0，不抛。"""
    try:
        n = 0
        left = MAX_UNTRACKED_BYTES
        last = b""
        with open(path, "rb") as f:
            while left > 0:
                chunk = f.read(min(65536, left))
                if not chunk:
                    break
                left -= len(chunk)
                n += chunk.count(b"\n")
                last = chunk[-1:]
        # 末尾没有换行的最后一行也算一行
        return n + (1 if last and last != b"\n" else 0)
    except OSError:
        return 0


def _safe_rel(rel: str):
    """校验 `file` 参数：只允许仓库内相对路径。返回 (rel, 错误)。"""
    rel = str(rel or "").replace("\\", "/").strip()
    if not rel:
        return "", _ti18n("git.err.file_required")
    if rel.startswith("/") or rel.startswith("-"):
        return "", _ti18n("git.err.file_relative_abs")
    if ":" in rel.split("/", 1)[0]:
        return "", _ti18n("git.err.file_relative_drive")
    if any(part == ".." for part in rel.split("/")):
        return "", _ti18n("git.err.file_no_dotdot")
    return rel, ""


def list_git_diff(cwd: str = ""):
    """改动文件清单：路径 / 状态 / +N -M。

    不是 git 仓库时返回 `git: False` + 可读原因（HTTP 200，便于 UI 直接提示）。
    """
    root, why = _repo_root(cwd)
    if not root:
        return {"ok": True, "git": False, "repo": "", "files": [], "count": 0,
                "note": _ti18n("git.note.not_a_repo", why=why)}
    ok, out, err = _git(root, ["status", "--porcelain"])
    if not ok:
        return {"ok": True, "git": True, "repo": root, "files": [], "count": 0,
                "note": _ti18n("git.note.status_failed",
                               err=(err.strip() or
                                    _ti18n("git.note.unknown_reason")))}
    staged = _numstat(root, cached=True)
    work = _numstat(root, cached=False)
    files = []
    for line in out.splitlines():
        if len(line) < 3:
            continue
        xy = line[:2]
        path = line[3:].strip()
        orig = ""
        if " -> " in path:
            try:
                orig, path = path.split(" -> ", 1)
            except ValueError:
                orig = ""
            orig = orig.strip().strip('"')
        path = path.strip().strip('"')
        if not path:
            continue
        adds, dels, binary = 0, 0, False
        for src in (staged, work):
            hit = src.get(path)
            if not hit and orig:
                hit = src.get(orig)
            if hit:
                adds += hit[0]
                dels += hit[1]
                binary = binary or hit[2]
        untracked = xy == "??"
        if untracked:
            adds = _count_lines(os.path.join(root, path))
        files.append({"path": path, "status": xy.strip() or "?",
                      "orig": orig, "adds": adds, "dels": dels,
                      "binary": binary, "untracked": untracked,
                      "staged": (not untracked) and bool(xy[:1].strip()),
                      "unstaged": (not untracked) and xy[1:2] not in (" ", "")})
    files.sort(key=lambda f: f["path"])
    return {"ok": True, "git": True, "repo": root, "files": files,
            "count": len(files),
            "note": "" if files else _ti18n("git.note.clean")}


def _synthetic_new_file(root: str, rel: str) -> str:
    """未跟踪文件的伪 diff（`git diff` 对它本来就是空的）。"""
    ap = os.path.join(root, rel)
    try:
        with open(ap, "rb") as f:
            raw = f.read(MAX_UNTRACKED_BYTES)
    except OSError as e:
        return "", _ti18n("git.note.unreadable", err=e)
    head = "--- /dev/null\n+++ b/%s\n" % rel
    if b"\0" in raw[:8192]:
        return head + _ti18n("git.note.binary") + "\n", ""
    text = _decode(raw)
    lines = text.splitlines()
    body = "\n".join("+" + ln for ln in lines)
    if text and not text.endswith("\n"):
        body += "\n" + _ti18n("git.note.no_trailing_newline")
    return head + body + ("\n" if body else ""), ""


def file_diff(file: str, cwd: str = ""):
    """单个文件的 unified diff（staged + unstaged 合并；未跟踪文件给伪 diff）。"""
    root, why = _repo_root(cwd)
    if not root:
        return {"ok": True, "git": False, "repo": "", "path": str(file or ""),
                "diff": "", "truncated": False, "lines": 0,
                "note": _ti18n("git.note.not_a_repo", why=why)}
    rel, bad = _safe_rel(file)
    if bad:
        return {"error": bad}, 400
    ap = os.path.realpath(os.path.join(root, rel))
    try:
        inside = os.path.commonpath([os.path.realpath(root), ap]) == \
            os.path.realpath(root)
    except (ValueError, OSError):
        inside = False
    if not inside:
        return {"error": _ti18n("git.err.file_outside_repo", rel=rel)}, 400

    text = ""
    note = ""
    # 有 HEAD 时用 `git diff HEAD`（一次给全 staged+unstaged）；空仓库回退分段拼。
    ok_head, _out, _err = _git(root, ["rev-parse", "--verify", "HEAD"], timeout=8.0)
    if ok_head:
        ok, out, err = _git(root, ["diff", "HEAD", "--", rel])
        if ok:
            text = out
        else:
            note = _ti18n("git.note.diff_failed",
                          err=(err.strip() or
                               _ti18n("git.note.unknown_reason")))
    if not text:
        parts = []
        for cached in (True, False):
            args = ["diff"] + (["--cached"] if cached else []) + ["--", rel]
            ok, out, _err = _git(root, args)
            if ok and out:
                parts.append(out)
        text = "".join(parts)
    if not text:
        ok_st, out_st, _err = _git(root, ["status", "--porcelain", "--", rel])
        if ok_st and out_st.strip().startswith("??"):
            text, note = _synthetic_new_file(root, rel)
        elif not note:
            note = _ti18n("git.note.no_uncommitted")

    truncated = len(text) > MAX_DIFF_CHARS
    if truncated:
        text = text[:MAX_DIFF_CHARS]
    return {"ok": True, "git": True, "repo": root, "path": rel, "diff": text,
            "truncated": truncated, "lines": text.count("\n") + (1 if text else 0),
            "note": note}
