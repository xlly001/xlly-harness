# -*- coding: utf-8 -*-
"""开发辅助与通用工具集（跨平台，纯 stdlib）。

[2026-10-03 新增] 补齐一批「天天要用但一直得绕 shell」的能力：
万能 HTTP 请求、归档打包解包、代码统计、目录树、磁盘占用、
编码转换、cron 解析。

为什么值得单独做：这些在 Windows 上找不到 curl/tree/du，
在手机上又常常没有 unzip —— 走 Python 实现两边都能跑。
"""
import io
import json
import os
import re
import urllib.error
import urllib.request

from .registry import tool
from ..quiet import note as _qnote

_MAX_READ = 4 * 1024 * 1024


@tool("http_request",
      "发一个 HTTP 请求。method 可 GET/POST/PUT/PATCH/DELETE/HEAD；"
      "headers 写成 'K: V; K2: V2'；body 是请求体。"
      "show_body=完整响应 / head=只看头。比 curl 稳，Windows 也能跑",
      {"url": {"type": "string"}, "method": {"type": "string"},
       "headers": {"type": "string"}, "body": {"type": "string"},
       "timeout": {"type": "integer"}, "show_body": {"type": "boolean"}},
      ["url"])
def http_request(url, method="GET", headers="", body="", timeout=20,
                 show_body=False):
    u = str(url).strip()
    if not u.lower().startswith(("http://", "https://")):
        u = "https://" + u
    m = str(method or "GET").upper()
    hdrs = {"User-Agent": "xlly/1.0"}
    for item in str(headers or "").split(";"):
        if ":" in item:
            k, v = item.split(":", 1)
            hdrs[k.strip()] = v.strip()
    data = None
    if body:
        data = str(body).encode("utf-8")
        if not any(k.lower() == "content-type" for k in hdrs):
            hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(u, data=data, headers=hdrs, method=m)
    try:
        t0 = __import__("time").time()
        with urllib.request.urlopen(req, timeout=int(timeout or 20)) as r:
            raw = r.read(_MAX_READ)
            code, resp_h = r.status, dict(r.headers)
            cost = (__import__("time").time() - t0) * 1000
    except urllib.error.HTTPError as e:
        raw = e.read(_MAX_READ) if hasattr(e, "read") else b""
        code, resp_h = e.code, dict(e.headers or {})
        cost = 0
    except Exception as e:
        return "[错误] 请求失败 %s -> %s: %s" % (u, type(e).__name__, e)

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("gbk", "ignore")

    lines = ["[%s] %s %s -> HTTP %s（%d 字节%s）"
             % ("ok" if code < 400 else "!!", m, u, code, len(raw),
                "，%.0f ms" % cost if cost else ""),
             "  响应头："]
    for k in ("Content-Type", "Content-Length", "Server", "Location",
              "Set-Cookie", "Cache-Control"):
        for rk, rv in resp_h.items():
            if rk.lower() == k.lower():
                lines.append("    %-16s %s" % (rk, str(rv)[:90]))
    if m == "HEAD" or not show_body:
        if not show_body and text.strip():
            lines.append("  正文：%d 字节（要看得加 show_body=true）" % len(raw))
        return "\n".join(lines)
    pretty = text
    ct = str(resp_h.get("Content-Type") or "")
    if "json" in ct.lower():
        try:
            pretty = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except Exception as _e:
            _qnote(_e, "tools/devkit.py:84")
    lines.append("  正文：")
    lines.append(pretty[:4000])
    if len(text) > 4000:
        lines.append("  ...（还有 %d 字符）" % (len(text) - 4000))
    return "\n".join(lines)


@tool("archive_tool",
      "归档操作。action=list 列出内容 / extract 解压到 to_dir / "
      "create 把 from_paths 打包成 out_path。支持 zip / tar.gz / tar",
      {"action": {"type": "string"}, "path": {"type": "string"},
       "to_dir": {"type": "string"}, "out_path": {"type": "string"},
       "from_paths": {"type": "string"}},
      ["action"])
def archive_tool(action, path="", to_dir="", out_path="", from_paths=""):
    import zipfile
    import tarfile
    a = str(action or "list").lower()

    if a == "create":
        srcs = [s.strip() for s in str(from_paths).split(",") if s.strip()]
        out = os.path.abspath(os.path.expanduser(str(out_path or "pack.zip")))
        if not srcs:
            return "[错误] create 要传 from_paths（逗号分隔）"
        try:
            # [2026-10-03 修] 原来来源不存在时静默跳过，于是「打包 2 个来源」
            # 的返回里可能只有 1 个文件，用户以为都打进去了。现在收集起来
            # 明说，并把实际入包的个数和来源个数分开报。
            missing = []
            added = 0
            if out.lower().endswith(".zip"):
                with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                    for s in srcs:
                        sp = os.path.abspath(os.path.expanduser(s))
                        if os.path.isfile(sp):
                            z.write(sp, os.path.basename(sp))
                            added += 1
                        elif os.path.isdir(sp):
                            one = 0
                            for dp, dn, fn in os.walk(sp):
                                dn[:] = [d for d in dn if d != "__pycache__"]
                                for f in fn:
                                    fp = os.path.join(dp, f)
                                    z.write(fp, os.path.relpath(
                                        fp, os.path.dirname(sp) or "."))
                                    one += 1
                            added += one
                        else:
                            missing.append(s)
            else:
                mode = "w:gz" if out.lower().endswith((".gz", ".tgz")) else "w"
                with tarfile.open(out, mode) as t:
                    for s in srcs:
                        sp = os.path.abspath(os.path.expanduser(s))
                        if os.path.exists(sp):
                            t.add(sp, arcname=os.path.basename(sp))
                            added += 1
                        else:
                            missing.append(s)
            size = os.path.getsize(out)
            msg = "[ok] 打进 %d 个条目 -> %s（%.1f KB）" % (
                added, out, size / 1024.0)
            if missing:
                msg += "\n  [!!] 这 %d 个来源不存在，已跳过：%s" % (
                    len(missing), "、".join(missing))
            if added == 0:
                msg = ("[!!] 一个来源都没打进（全部不存在？）：%s\n"
                       "  空的归档已生成：%s" % ("、".join(missing), out))
            return msg
        except Exception as e:
            return "[错误] 打包失败：%s: %s" % (type(e).__name__, e)

    p = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isfile(p):
        return "[错误] 归档文件不存在：%s" % p
    try:
        if p.lower().endswith(".zip"):
            with zipfile.ZipFile(p) as z:
                items = [(i.filename, i.file_size, i.date_time) for i in
                         z.infolist()]
            opener = None
        elif tarfile.is_tarfile(p):
            with tarfile.open(p) as t:
                items = [(m.name, m.size, m.mtime) for m in t.getmembers()]
            opener = "tar"
        else:
            return "[错误] 认不出这个归档格式（支持 zip / tar / tar.gz）"
    except Exception as e:
        return "[错误] 打不开：%s: %s" % (type(e).__name__, e)

    if a.startswith("l"):
        total = sum(i[1] for i in items)
        out = ["[ok] %s：%d 个条目，解压后 %.1f KB" % (
            os.path.basename(p), len(items), total / 1024.0)]
        for name, size, _ in items[:60]:
            out.append("  %9d  %s" % (size, name))
        if len(items) > 60:
            out.append("  ...（还有 %d 个）" % (len(items) - 60))
        return "\n".join(out)

    target = os.path.abspath(os.path.expanduser(
        str(to_dir) or os.path.splitext(p)[0]))
    try:
        os.makedirs(target, exist_ok=True)
        if opener is None:
            with zipfile.ZipFile(p) as z:
                z.extractall(target)
        else:
            with tarfile.open(p) as t:
                t.extractall(target)
    except Exception as e:
        return "[错误] 解压失败：%s: %s" % (type(e).__name__, e)
    return "[ok] 已解压 %d 个条目到 %s" % (len(items), target)


_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv",
              "runtime", "dist", "build", ".idea", ".vscode", "py-libs",
              "_bak", "backups"}
_CODE_EXT = {".py", ".js", ".ts", ".jsx", ".tsx", ".vue", ".go", ".java",
             ".c", ".h", ".cpp", ".hpp", ".cs", ".rs", ".rb", ".php",
             ".swift", ".kt", ".sh", ".bat", ".ps1", ".sql", ".lua", ".pl"}
_COMMENT = {
    ".py": ("#", None), ".sh": ("#", None), ".rb": ("#", None),
    ".pl": ("#", None), ".ps1": ("#", None), ".yaml": ("#", None),
    ".yml": ("#", None), ".js": ("//", ("/*", "*/")),
    ".ts": ("//", ("/*", "*/")), ".go": ("//", ("/*", "*/")),
    ".java": ("//", ("/*", "*/")), ".c": ("//", ("/*", "*/")),
    ".h": ("//", ("/*", "*/")), ".cpp": ("//", ("/*", "*/")),
    ".cs": ("//", ("/*", "*/")), ".rs": ("//", ("/*", "*/")),
    ".kt": ("//", ("/*", "*/")), ".php": ("//", ("/*", "*/")),
    ".sql": ("--", None), ".lua": ("--", None),
}


@tool("code_stats",
      "统计一个项目的代码规模：文件数、总行数、代码/注释/空行占比、"
      "按语言分布、最大的几个文件。接手陌生项目第一步就用它",
      {"path": {"type": "string"}, "limit": {"type": "integer"}},
      ["path"])
def code_stats(path, limit=12):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isdir(root):
        return "[错误] 不是目录：%s" % root
    by_ext = {}
    total = {"files": 0, "lines": 0, "code": 0, "comment": 0, "blank": 0}
    biggest = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in _SKIP_DIRS]
        for f in fn:
            ext = os.path.splitext(f)[1].lower()
            if ext not in _CODE_EXT:
                continue
            fp = os.path.join(dp, f)
            try:
                if os.path.getsize(fp) > _MAX_READ:
                    continue
                with io.open(fp, encoding="utf-8", errors="ignore") as fh:
                    lines = fh.read().splitlines()
            except Exception:
                continue
            one, block = _COMMENT.get(ext, ("#", None))
            in_block = False
            c = cm = bl = 0
            for ln in lines:
                s = ln.strip()
                if not s:
                    bl += 1
                    continue
                if block and in_block:
                    cm += 1
                    if block[1] in s:
                        in_block = False
                    continue
                if block and block[0] in s:
                    cm += 1
                    if block[1] not in s.split(block[0], 1)[1]:
                        in_block = True
                    continue
                if s.startswith(one):
                    cm += 1
                    continue
                c += 1
            d = by_ext.setdefault(ext, {"files": 0, "lines": 0, "code": 0,
                                        "comment": 0})
            d["files"] += 1
            d["lines"] += len(lines)
            d["code"] += c
            d["comment"] += cm
            total["files"] += 1
            total["lines"] += len(lines)
            total["code"] += c
            total["comment"] += cm
            total["blank"] += bl
            biggest.append((len(lines), os.path.relpath(fp, root)))

    if not total["files"]:
        return "[ok] 没扫到代码文件（认的语言：%s）" % ", ".join(
            sorted(_CODE_EXT)[:12])
    biggest.sort(reverse=True)
    out = ["[ok] %s" % root,
           "  代码文件 : %d 个" % total["files"],
           "  总行数   : %d" % total["lines"],
           "  代码行   : %d（%.0f%%）" % (
               total["code"], total["code"] * 100.0 / max(1, total["lines"])),
           "  注释行   : %d（%.0f%%）" % (
               total["comment"], total["comment"] * 100.0 / max(1, total["lines"])),
           "  空行     : %d" % total["blank"],
           "  按语言："]
    for ext, d in sorted(by_ext.items(), key=lambda x: -x[1]["lines"])[:10]:
        out.append("    %-8s %4d 文件 %7d 行 %7d 代码"
                   % (ext, d["files"], d["lines"], d["code"]))
    out.append("  最大的文件：")
    for n, rel in biggest[:int(limit or 12)]:
        out.append("    %7d 行  %s" % (n, rel))
    return "\n".join(out)


_TODO_RX = re.compile(
    r"(?:#|//|/\*|<!--|--)\s*(TODO|FIXME|HACK|XXX|BUG|WARN(?:ING)?|"
    r"待办|待修|待优化)\b[:：]?\s*(.{0,100})", re.I)


@tool("todo_scan",
      "扫描代码里的 TODO / FIXME / HACK / 待办 注释，按类型归类。"
      "接手项目时一眼看清还欠什么",
      {"path": {"type": "string"}, "limit": {"type": "integer"},
       "kind": {"type": "string"}},
      ["path"])
def todo_scan(path, limit=60, kind=""):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.exists(root):
        return "[错误] 路径不存在：%s" % root
    want = str(kind).strip().upper()
    rows, stat = [], {}
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in _SKIP_DIRS]
        for f in fn:
            if os.path.splitext(f)[1].lower() not in _CODE_EXT:
                continue
            fp = os.path.join(dp, f)
            try:
                if os.path.getsize(fp) > _MAX_READ:
                    continue
                with io.open(fp, encoding="utf-8", errors="ignore") as fh:
                    for no, line in enumerate(fh, 1):
                        m = _TODO_RX.search(line)
                        if not m:
                            continue
                        tag = m.group(1).upper()
                        if want and want not in tag:
                            continue
                        stat[tag] = stat.get(tag, 0) + 1
                        rows.append((tag, os.path.relpath(fp, root), no,
                                     m.group(2).strip()))
            except Exception:
                continue
    if not rows:
        return "[ok] 没扫到 TODO/FIXME 之类的注释"
    out = ["[ok] 共 %d 条待办：%s" % (
        len(rows), "、".join("%s %d" % (k, v)
                             for k, v in sorted(stat.items(), key=lambda x: -x[1])))]
    for tag, rel, no, txt in rows[:int(limit or 60)]:
        out.append("  %-7s %s:%d\n      %s" % (tag, rel, no, txt[:90]))
    if len(rows) > int(limit or 60):
        out.append("  ...（还有 %d 条）" % (len(rows) - int(limit or 60)))
    return "\n".join(out)


@tool("dir_tree",
      "生成目录树（自带 tree 命令的替代，跨平台）。depth 控制层数，"
      "filter 只看含关键词的路径，show_size 显示文件大小",
      {"path": {"type": "string"}, "depth": {"type": "integer"},
       "filter": {"type": "string"}, "show_size": {"type": "boolean"},
       "limit": {"type": "integer"}},
      ["path"])
def dir_tree(path, depth=3, filter="", show_size=False, limit=400):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isdir(root):
        return "[错误] 不是目录：%s" % root
    kw = str(filter or "").lower()
    maxd = max(1, min(10, int(depth or 3)))
    cap = max(20, min(3000, int(limit or 400)))
    out = [os.path.basename(root) + "/"]
    count = [0]

    def walk(d, prefix, level):
        if level > maxd or count[0] > cap:
            return
        try:
            names = sorted(os.listdir(d))
        except Exception:
            return
        dirs = [n for n in names if os.path.isdir(os.path.join(d, n))]
        files = [n for n in names if not os.path.isdir(os.path.join(d, n))]
        if kw:
            dirs = [n for n in dirs if kw in n.lower()]
            files = [n for n in files if kw in n.lower()]
        items = [("d", n) for n in dirs] + [("f", n) for n in files]
        for i, (t, n) in enumerate(items):
            last = i == len(items) - 1
            branch = "└─ " if last else "├─ "
            fp = os.path.join(d, n)
            extra = ""
            if show_size and t == "f":
                try:
                    extra = "  (%s)" % _human(os.path.getsize(fp))
                except Exception:
                    extra = ""
            out.append("%s%s%s%s%s" % (prefix, branch, n,
                                       "/" if t == "d" else "", extra))
            count[0] += 1
            if count[0] > cap:
                return
            if t == "d":
                walk(fp, prefix + ("   " if last else "│  "), level + 1)

    walk(root, "", 1)
    if count[0] > cap:
        out.append("...（超过 %d 项已截断，调小 depth 或加 filter）" % cap)
    return "[ok] %s\n%s" % (root, "\n".join(out))


def _human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0
    return "%d B" % n


@tool("du_scan",
      "看目录里谁最占地方：按子目录/文件汇总大小，从大到小排。"
      "top 控制显示几个。找「磁盘满了是谁干的」就用它",
      {"path": {"type": "string"}, "top": {"type": "integer"},
       "depth": {"type": "integer"}},
      ["path"])
def du_scan(path, top=15, depth=1):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isdir(root):
        return "[错误] 不是目录：%s" % root
    d = max(1, min(4, int(depth or 1)))

    def size_of(p, level):
        if level > d:
            return 0
        total = 0
        try:
            for name in os.listdir(p):
                fp = os.path.join(p, name)
                try:
                    if os.path.islink(fp):
                        continue
                    if os.path.isfile(fp):
                        total += os.path.getsize(fp)
                    elif os.path.isdir(fp):
                        total += size_of(fp, level + 1)
                except Exception:
                    continue
        except Exception:
            return 0
        return total

    entries = []
    try:
        for name in os.listdir(root):
            fp = os.path.join(root, name)
            try:
                if os.path.islink(fp):
                    continue
                if os.path.isfile(fp):
                    entries.append((os.path.getsize(fp), name, "文件"))
                elif os.path.isdir(fp):
                    entries.append((size_of(fp, 2), name + "/", "目录"))
            except Exception:
                continue
    except Exception as e:
        return "[错误] 读不了目录：%s" % e

    if not entries:
        return "[ok] 目录是空的"
    entries.sort(reverse=True)
    total = sum(e[0] for e in entries)
    out = ["[ok] %s 合计 %s（%d 个条目）" % (root, _human(total), len(entries)),
           "  占比   大小        名称"]
    for sz, name, kind in entries[:int(top or 15)]:
        pct = sz * 100.0 / total if total else 0
        out.append("  %5.1f%%  %10s  %s" % (pct, _human(sz), name))
    if len(entries) > int(top or 15):
        out.append("  ...（还有 %d 个较小的条目）"
                   % (len(entries) - int(top or 15)))
    return "\n".join(out)


@tool("encoding_tool",
      "文本编码处理。action=detect 猜编码 / convert 转成 target 编码 / "
      "read 按指定编码读文件。处理乱码、转换 GBK/UTF-8 时用",
      {"path": {"type": "string"}, "action": {"type": "string"},
       "target": {"type": "string"}, "out_path": {"type": "string"}},
      ["path"])
def encoding_tool(path, action="detect", target="utf-8", out_path=""):
    p = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isfile(p):
        return "[错误] 文件不存在：%s" % p
    with open(p, "rb") as f:
        raw = f.read(_MAX_READ)
    a = str(action or "detect").lower()

    if a == "detect":
        try:
            raw.decode("utf-8")
            utf8_ok = True
        except UnicodeDecodeError:
            utf8_ok = False
        if raw.startswith(b"\xef\xbb\xbf"):
            guess, note = "utf-8-sig", "有 BOM"
        elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            guess, note = "utf-16", "有 BOM"
        elif utf8_ok:
            guess, note = "utf-8", "能按 UTF-8 解出来"
        else:
            try:
                raw.decode("gbk")
                guess, note = "gbk", "按 UTF-8 解会报错、按 GBK 能解，多半是中文 GBK"
            except UnicodeDecodeError:
                guess, note = "unknown", "UTF-8 / GBK 都解不了，可能是二进制"
        head = ""
        try:
            head = raw[:200].decode(guess if guess != "unknown" else "utf-8",
                                    "ignore")
        except Exception as _e:
            _qnote(_e, "tools/devkit.py:515")
        return ("[ok] 猜测编码：%s（%s）\n"
                "  文件大小：%s\n"
                "  开头预览：%s"
                % (guess, note, _human(len(raw)), head.replace("\n", "\\n")[:120]))

    src = "utf-8"
    if raw.startswith(b"\xef\xbb\xbf"):
        src = "utf-8-sig"
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        src = "utf-16"
    elif not _try_utf8(raw):
        src = "gbk"
    try:
        text = raw.decode(src, "strict")
    except Exception:
        text = raw.decode(src, "ignore")
    tgt = str(target or "utf-8").lower()
    out = os.path.abspath(os.path.expanduser(
        str(out_path) or (os.path.splitext(p)[0] + "." + tgt.replace("-", ""))))
    try:
        with open(out, "w", encoding=tgt, newline="") as f:
            f.write(text)
    except Exception as e:
        return "[错误] 写文件失败（目标编码认不出？）：%s" % e
    return ("[ok] %s -> %s\n  转换：%s -> %s\n  输出：%s（%s）"
            % (os.path.basename(p), tgt, src, tgt, out,
               _human(os.path.getsize(out))))


def _try_utf8(raw):
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


_CRON_ALIAS = {"@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *",
               "@monthly": "0 0 1 * *", "@weekly": "0 0 * * 0",
               "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
               "@hourly": "0 * * * *"}
_DOW_CN = "日一二三四五六"


@tool("cron_parse",
      "解析 cron 表达式，算出接下来几次执行时间。支持 5 段式和 "
      "@daily/@hourly 这类别名。看到定时任务不确定它什么时候跑就用它",
      {"expr": {"type": "string"}, "count": {"type": "integer"}},
      ["expr"])
def cron_parse(expr, count=5):
    import time as _t
    e = str(expr).strip()
    e = _CRON_ALIAS.get(e.lower(), e)
    parts = e.split()
    if len(parts) == 6:
        parts = parts[1:]          # 带秒的六段式，忽略秒
    if len(parts) != 5:
        return ("[错误] 认不出这个表达式（要 5 段：分 时 日 月 周）：%s\n"
                "  例：0 8 * * * = 每天 8:00" % expr)

    def parse_field(field, lo, hi):
        vals = set()
        for piece in field.split(","):
            step = 1
            if "/" in piece:
                piece, s = piece.split("/", 1)
                try:
                    step = max(1, int(s))
                except ValueError:
                    return None
            if piece in ("*", "?"):
                vals.update(range(lo, hi + 1, step))
                continue
            if "-" in piece:
                try:
                    a, b = piece.split("-", 1)
                    vals.update(range(int(a), int(b) + 1, step))
                except ValueError:
                    return None
                continue
            try:
                vals.add(int(piece))
            except ValueError:
                return None
        return {v for v in vals if lo <= v <= hi} or None

    mi = parse_field(parts[0], 0, 59)
    hr = parse_field(parts[1], 0, 23)
    dm = parse_field(parts[2], 1, 31)
    mo = parse_field(parts[3], 1, 12)
    dw = parse_field(parts[4].replace("7", "0"), 0, 6)
    if None in (mi, hr, dm, mo, dw):
        return "[错误] 表达式里有认不出的部分：%s" % expr

    now = _t.localtime()
    t = _t.mktime((now.tm_year, now.tm_mon, now.tm_mday,
                   now.tm_hour, now.tm_min, 0, 0, 0, -1)) + 60
    found = []
    limit = 60 * 24 * 366 * 2          # 最多往前找两年
    while len(found) < max(1, int(count or 5)) and limit > 0:
        lt = _t.localtime(t)
        if (lt.tm_min in mi and lt.tm_hour in hr and lt.tm_mday in dm
                and lt.tm_mon in mo and lt.tm_wday in dw):
            found.append(_t.strftime("%Y-%m-%d %H:%M 周", lt)
                         + _DOW_CN[lt.tm_wday])
        t += 60
        limit -= 1
    if not found:
        return "[!!] 两年内没找到执行时间，表达式可能永不触发：%s" % expr
    return ("[ok] %s\n  接下来 %d 次：\n    %s"
            % (expr, len(found), "\n    ".join(found)))
