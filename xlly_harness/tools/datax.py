# -*- coding: utf-8 -*-
"""数据处理与编码工具集（跨平台通用，纯 stdlib）。

[2026-10-03 新增] 此前 390 个工具里没有一个能直接干这些事：
转 base64、算哈希、格式化 JSON、CSV 转 JSON、正则抽字段、算时间戳。
agent 每次都得绕道 run_shell 拼一行 python，既不稳也不直观。

这一批没有平台依赖，Windows / Termux / Linux / macOS 全都能用。
"""
import base64
import binascii
import csv
import hashlib
import io
import json
import random
import re
import string
import time
import urllib.parse
from datetime import datetime, timezone, timedelta

from .registry import tool
from ..quiet import note as _qnote


def _truncate(s, limit=4000):
    s = str(s)
    if len(s) <= limit:
        return s
    return s[:limit] + "\n...（还有 %d 字符未显示）" % (len(s) - limit)


def _jsonl_hint(text):
    """JSON 解析失败时识别"其实是 JSONL"并给出可操作提示。"""
    lines = [x for x in str(text).splitlines() if x.strip()]
    if len(lines) < 2:
        return ""
    for line in lines:
        try:
            json.loads(line)
        except ValueError:
            return ""
    return ("；这 %d 行每行都是合法 JSON —— 更像 JSONL，"
            "请先转成数组（首尾加 [ ]、行间加逗号）" % len(lines))


@tool("b64_codec",
      "base64 编解码。action=encode 把文本转 base64，action=decode 还原。"
      "urlsafe=True 用 URL 安全字符集（- 和 _）",
      {"text": {"type": "string"}, "action": {"type": "string"},
       "urlsafe": {"type": "boolean"}},
      ["text"])
def b64_codec(text, action="encode", urlsafe=False):
    raw = str(text)
    try:
        if str(action or "encode").lower().startswith("d"):
            data = raw.strip()
            if urlsafe:
                data = data.replace("-", "+").replace("_", "/")
            bad = [(i, c) for i, c in enumerate(data)
                   if not (c.isalnum() or c in "+/=_-")]
            if bad:
                i, c = bad[0]
                return ("[错误] base64 含非法字符 %r（第 %d 位，共 %d 处）；"
                        "请检查是否混入了空白/换行以外的符号"
                        % (c, i + 1, len(bad)))
            if not urlsafe and ("-" in data or "_" in data):
                return ("[错误] 输入含 URL-safe 字符 -/_，标准 base64 会**静默忽略**"
                        "它们并解出错误字节；请传 urlsafe=True")
            pad = (-len(data)) % 4
            b = base64.b64decode(data + "=" * pad, validate=True)
            try:
                return "[ok] 解码结果：\n" + _truncate(b.decode("utf-8"))
            except UnicodeDecodeError:
                return ("[ok] 解码得到二进制（%d 字节），十六进制：\n%s"
                        % (len(b), binascii.hexlify(b[:256]).decode()))
        b = raw.encode("utf-8")
        out = (base64.urlsafe_b64encode(b) if urlsafe
               else base64.b64encode(b)).decode("ascii")
        return "[ok] 编码结果：\n" + _truncate(out)
    except (binascii.Error, ValueError) as e:
        return ("[错误] base64 处理失败：%s（常见原因：长度不是 4 的倍数、"
                "或混入了非法字符）" % e)
    except Exception as e:
        return "[错误] base64 处理失败：%s: %s" % (type(e).__name__, e)


@tool("hash_text",
      "算文本的哈希。algo 可 md5 / sha1 / sha256 / sha512（默认 sha256）",
      {"text": {"type": "string"}, "algo": {"type": "string"},
       "upper": {"type": "boolean"}},
      ["text"])
def hash_text(text, algo="sha256", upper=False):
    name = str(algo or "sha256").lower().replace("-", "")
    try:
        h = hashlib.new(name)
    except Exception:
        return ("[错误] 不支持的算法 %s。可用：md5 / sha1 / sha256 / sha384 / "
                "sha512 / blake2b" % algo)
    h.update(str(text).encode("utf-8"))
    d = h.hexdigest()
    return "[ok] %s = %s" % (name, d.upper() if upper else d)


@tool("uuid_gen", "生成随机 UUID，count 个（默认 1）。short=True 去掉横线",
      {"count": {"type": "integer"}, "short": {"type": "boolean"}}, [])
def uuid_gen(count=1, short=False):
    import uuid as _uuid
    n = max(1, min(100, int(count or 1)))
    out = []
    for _ in range(n):
        u = str(_uuid.uuid4())
        out.append(u.replace("-", "") if short else u)
    return "[ok] 生成 %d 个：\n  %s" % (n, "\n  ".join(out))


@tool("json_tool",
      "JSON 处理。action=format 美化 / validate 校验 / minify 压缩 / "
      "get 按点号路径取值（如 data.items.0.name）。path 只在 action=get 时用",
      {"text": {"type": "string"}, "action": {"type": "string"},
       "path": {"type": "string"}},
      ["text"])
def json_tool(text, action="format", path=""):
    a = str(action or "format").lower()
    try:
        d = json.loads(str(text))
    except ValueError as e:
        return "[错误] 不是合法 JSON：%s%s" % (e, _jsonl_hint(text))
    if a == "validate":
        kind = ("对象 %d 键" % len(d) if isinstance(d, dict)
                else "数组 %d 项" % len(d) if isinstance(d, list)
                else type(d).__name__)
        return "[ok] JSON 合法，根类型：%s" % kind
    if a == "minify":
        return "[ok] " + _truncate(json.dumps(d, ensure_ascii=False,
                                              separators=(",", ":")))
    if a == "get":
        cur = d
        for part in str(path or "").split("."):
            if not part:
                continue
            try:
                if isinstance(cur, list):
                    cur = cur[int(part)]
                elif isinstance(cur, dict):
                    cur = cur[part]
                else:
                    return "[错误] 路径在 %s 处断了（当前是 %s）" % (part, type(cur).__name__)
            except (IndexError, KeyError, TypeError, ValueError):
                where = ("%d 项" % len(cur) if isinstance(cur, list)
                         else ("、".join(str(k) for k in list(cur)[:8])
                               if isinstance(cur, dict) else type(cur).__name__))
                return ("[错误] 路径取不到：%s（当前是 %s，可用：%s）"
                        % (part, type(cur).__name__, where or "(空)"))
        if isinstance(cur, (dict, list)):
            return "[ok] " + _truncate(json.dumps(cur, ensure_ascii=False, indent=2))
        return "[ok] %r" % (cur,)
    return "[ok] " + _truncate(json.dumps(d, ensure_ascii=False, indent=2))


@tool("csv_tool",
      "CSV 与 JSON 互转。action=to_json 把 CSV 转成 JSON 数组；"
      "action=to_csv 把 JSON 数组转成 CSV。delimiter 默认逗号",
      {"text": {"type": "string"}, "action": {"type": "string"},
       "delimiter": {"type": "string"}},
      ["text"])
def csv_tool(text, action="to_json", delimiter=","):
    raw = str(text).strip().lstrip("\ufeff")
    d = str(delimiter or ",")[:1]
    a = str(action or "to_json").lower()
    if a in ("to_csv", "csv"):
        try:
            data = json.loads(raw)
        except Exception as e:
            return "[错误] 转 CSV 需要 JSON 数组：%s" % e
        if not isinstance(data, list):
            return "[错误] 顶层要是数组，现在是 %s" % type(data).__name__
        buf = io.StringIO()
        keys = []
        for row in data:
            if isinstance(row, dict):
                for k in row:
                    if k not in keys:
                        keys.append(k)
        if keys:
            w = csv.DictWriter(buf, fieldnames=keys, delimiter=d,
                               extrasaction="ignore")
            w.writeheader()
            for row in data:
                w.writerow(row if isinstance(row, dict) else {"value": row})
        else:
            w = csv.writer(buf, delimiter=d)
            for row in data:
                w.writerow(row if isinstance(row, list) else [row])
        return "[ok] CSV（%d 行）：\n%s" % (len(data) + 1, _truncate(buf.getvalue()))
    try:
        rows = list(csv.reader(io.StringIO(raw), delimiter=d))
    except csv.Error as e:
        return ("[错误] CSV 解析失败：%s（常见原因：引号未成对、引号内有换行"
                "但未闭合）" % e)
    rows = [r for r in rows if r]   # 空行不是数据
    if not rows:
        return "[错误] 没有内容"
    head = rows[0]
    dup = sorted({h for h in head if head.count(h) > 1})
    if dup:
        return ("[错误] CSV 表头有重复列：%s（转 JSON 时后一列会覆盖前一列，"
                "请先改名）" % "、".join(dup))
    bad = ["第 %d 行 %d 列" % (i, len(r))
           for i, r in enumerate(rows[1:], start=2) if len(r) != len(head)]
    if bad:
        return ("[错误] CSV 列数不齐，拒绝猜对齐方式（表头 %d 列）：%s%s"
                % (len(head), "；".join(bad[:5]),
                   "…共 %d 处" % len(bad) if len(bad) > 5 else ""))
    out = []
    for r in rows[1:]:
        item = {}
        for i, k in enumerate(head):
            item[k] = r[i]
        out.append(item)
    return "[ok] 转换出 %d 条：\n%s" % (
        len(out), _truncate(json.dumps(out, ensure_ascii=False, indent=2)))


@tool("url_tool",
      "URL 处理。action=encode 编码 / decode 解码 / parse 拆解成协议、主机、"
      "路径、查询参数",
      {"text": {"type": "string"}, "action": {"type": "string"}},
      ["text"])
def url_tool(text, action="encode"):
    s = str(text)
    a = str(action or "encode").lower()
    if a.startswith("d"):
        return "[ok] " + urllib.parse.unquote(s)
    if a.startswith("p"):
        u = urllib.parse.urlsplit(s)
        q = urllib.parse.parse_qs(u.query)
        lines = ["协议   : %s" % u.scheme, "主机   : %s" % u.netloc,
                 "路径   : %s" % u.path, "查询   : %s" % (u.query or "(无)"),
                 "锚点   : %s" % (u.fragment or "(无)")]
        if q:
            lines.append("参数   :")
            for k, v in q.items():
                lines.append("  %-16s = %s" % (k, ", ".join(v)))
        return "[ok]\n  " + "\n  ".join(lines)
    return "[ok] " + urllib.parse.quote(s, safe="")


@tool("regex_tool",
      "正则处理。action=find 找全部匹配 / search 找第一个 / sub 替换 / "
      "split 切分。flags 可含 i(忽略大小写) m(多行) s(点匹配换行)",
      {"text": {"type": "string"}, "pattern": {"type": "string"},
       "action": {"type": "string"}, "replace": {"type": "string"},
       "flags": {"type": "string"}},
      ["text", "pattern"])
def regex_tool(text, pattern, action="find", replace="", flags=""):
    fl = 0
    f = str(flags or "").lower()
    if "i" in f:
        fl |= re.IGNORECASE
    if "m" in f:
        fl |= re.MULTILINE
    if "s" in f:
        fl |= re.DOTALL
    try:
        rx = re.compile(str(pattern), fl)
    except Exception as e:
        return "[错误] 正则不合法：%s" % e
    s = str(text)
    a = str(action or "find").lower()
    try:
        if a == "sub":
            out, n = rx.subn(str(replace), s)
            return "[ok] 替换 %d 处：\n%s" % (n, _truncate(out))
        if a == "split":
            parts = rx.split(s)
            return "[ok] 切成 %d 段：\n  %s" % (
                len(parts), "\n  ".join(p for p in parts[:60]))
        if a == "search":
            m = rx.search(s)
            if not m:
                return "[!!] 没有匹配"
            g = m.groupdict()
            extra = ("\n  分组：%s" % json.dumps(g, ensure_ascii=False)) if g else ""
            return "[ok] 命中于 %d-%d：%r%s" % (m.start(), m.end(), m.group(0), extra)
        ms = rx.findall(s)
        if not ms:
            return "[!!] 没有匹配"
        if ms and isinstance(ms[0], tuple):
            body = "\n  ".join(" | ".join(str(x) for x in m) for m in ms[:60])
        else:
            body = "\n  ".join(str(m) for m in ms[:60])
        return "[ok] 找到 %d 个匹配：\n  %s%s" % (
            len(ms), body, "\n  ...（只显示前 60 个）" if len(ms) > 60 else "")
    except Exception as e:
        return "[错误] 执行失败：%s: %s" % (type(e).__name__, e)


@tool("text_diff",
      "对比两段文本的差异，输出行级 +/- 列表。适合比配置、比输出、比版本",
      {"a": {"type": "string"}, "b": {"type": "string"},
       "context": {"type": "integer"}},
      ["a", "b"])
def text_diff(a, b, context=0):
    import difflib
    la = str(a).splitlines()
    lb = str(b).splitlines()
    try:
        n = int(context or 0)
    except (TypeError, ValueError):
        return "[错误] context 必须是整数（收到 %r）" % (context,)
    out = list(difflib.unified_diff(la, lb, fromfile="A", tofile="B",
                                    lineterm="", n=n))
    if not out:
        return "[ok] 两段完全一致（各 %d 行）" % len(la)
    adds = sum(1 for l in out if l.startswith("+") and not l.startswith("+++"))
    dels = sum(1 for l in out if l.startswith("-") and not l.startswith("---"))
    return "[ok] A %d 行 / B %d 行，新增 %d 行、删除 %d 行：\n%s" % (
        len(la), len(lb), adds, dels, _truncate("\n".join(out), 3000))


@tool("jwt_decode",
      "解析 JWT 的三段内容（不验签）。看 header 里的算法、payload 里的"
      "过期时间与声明。排查登录态、token 失效时用",
      {"token": {"type": "string"}}, ["token"])
def jwt_decode(token):
    raw = str(token).strip()
    parts = raw.split(".")
    if len(parts) < 2:
        return "[错误] 不像 JWT（应该有 2~3 段用点分隔，现在 %d 段）" % len(parts)

    def _seg(s):
        s = s.replace("-", "+").replace("_", "/")
        s += "=" * ((-len(s)) % 4)
        return json.loads(base64.b64decode(s).decode("utf-8"))

    lines = []
    try:
        h = _seg(parts[0])
        lines.append("头部   : " + json.dumps(h, ensure_ascii=False))
    except Exception as e:
        lines.append("头部   : 解析失败 %s" % e)
    try:
        p = _seg(parts[1])
        lines.append("载荷   : " + json.dumps(p, ensure_ascii=False,
                                              indent=2).replace("\n", "\n         "))
        if isinstance(p, dict) and "exp" in p:
            try:
                exp = datetime.fromtimestamp(int(p["exp"]), timezone.utc)
                now = datetime.now(timezone.utc)
                left = (exp - now).total_seconds()
                state = ("已过期 %.1f 小时" % (-left / 3600) if left < 0
                         else "还有 %.1f 小时" % (left / 3600))
                lines.append("过期   : %s UTC（%s）"
                             % (exp.strftime("%Y-%m-%d %H:%M:%S"), state))
            except Exception as _e:
                _qnote(_e, "tools/datax.py:310")
    except Exception as e:
        lines.append("载荷   : 解析失败 %s" % e)
    lines.append("签名   : %s（未验签）"
                 % ("有" if len(parts) > 2 and parts[2] else "无"))
    return "[ok]\n  " + "\n  ".join(lines)


@tool("random_gen",
      "生成随机串/密码。length 长度，count 个数，"
      "charset 可选 alnum(默认) / digits / hex / letters / strong(含符号)",
      {"length": {"type": "integer"}, "count": {"type": "integer"},
       "charset": {"type": "string"}},
      [])
def random_gen(length=16, count=5, charset="alnum"):
    pools = {
        "alnum": string.ascii_letters + string.digits,
        "digits": string.digits,
        "hex": "0123456789abcdef",
        "letters": string.ascii_letters,
        "strong": (string.ascii_letters + string.digits + "!@#$%^&*-_=+?"),
    }
    pool = pools.get(str(charset or "alnum").lower(), pools["alnum"])
    n = max(1, min(64, int(length or 16)))
    c = max(1, min(50, int(count or 5)))
    rnd = random.SystemRandom()
    out = ["".join(rnd.choice(pool) for _ in range(n)) for _ in range(c)]
    return "[ok] %d 个 %d 位随机串（字符集 %s）：\n  %s" % (
        c, n, charset, "\n  ".join(out))


@tool("text_stats",
      "统计一段文本：行数、字符数、词数、各字符出现次数前 N。"
      "top 控制返回前几个高频词（默认 10）",
      {"text": {"type": "string"}, "top": {"type": "integer"}}, ["text"])
def text_stats(text, top=10):
    s = str(text)
    lines = s.splitlines()
    words = re.findall(r"[A-Za-z0-9_]+", s)
    cn = re.findall(r"[\u4e00-\u9fff]", s)
    freq = {}
    for w in words:
        w2 = w.lower()
        freq[w2] = freq.get(w2, 0) + 1
    topn = sorted(freq.items(), key=lambda x: (-x[1], x[0]))[:max(1, int(top or 10))]
    body = "、".join("%s(%d)" % (k, v) for k, v in topn) or "(无)"
    return ("[ok] 总行数 : %d（非空 %d）\n"
            "  字符数 : %d\n"
            "  中文字 : %d\n"
            "  英文词 : %d（不重复 %d）\n"
            "  高频词 : %s"
            % (len(lines), sum(1 for l in lines if l.strip()),
               len(s), len(cn), len(words), len(freq), body))


@tool("time_conv",
      "时间转换。action=now 当前时间 / epoch 时间戳转日期 / to_epoch 日期转"
      "时间戳 / ts 解析任意时间戳。ts_or_date 传时间戳或 '2026-10-03 12:00:00'",
      {"action": {"type": "string"}, "ts_or_date": {"type": "string"}},
      [])
def time_conv(action="now", ts_or_date=""):
    a = str(action or "now").lower()
    now = datetime.now()
    utc = datetime.now(timezone.utc)
    if a == "now":
        return ("[ok] 本地时间 : %s\n"
                "  UTC      : %s\n"
                "  时间戳   : %.0f（秒）\n"
                "  星期     : %s\n"
                "  时区     : %s"
                % (now.strftime("%Y-%m-%d %H:%M:%S"),
                   utc.strftime("%Y-%m-%d %H:%M:%S"),
                   time.time(),
                   "一二三四五六日"[now.weekday()],
                   time.strftime("%z")))
    v = str(ts_or_date or "").strip()
    if not v:
        return "[错误] 这个 action 需要传 ts_or_date"
    if a in ("to_epoch", "epoch_of"):
        fmts = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                "%Y/%m/%d %H:%M:%S", "%Y/%m/%d")
        for f in fmts:
            try:
                dt = datetime.strptime(v, f)
                return "[ok] %s -> 时间戳 %d（本地时区）" % (v, int(dt.timestamp()))
            except Exception:
                continue
        return "[错误] 认不出这个日期格式，试试 2026-10-03 12:00:00"
    try:
        num = float(v)
    except Exception:
        return "[错误] 不是数字时间戳：%s" % v
    if num > 1e11:
        num = num / 1000.0
    return ("[ok] 时间戳 %s ->\n  本地 : %s\n  UTC  : %s\n  星期 : %s"
            % (v,
               datetime.fromtimestamp(num).strftime("%Y-%m-%d %H:%M:%S"),
               datetime.fromtimestamp(num, timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
               "一二三四五六日"[datetime.fromtimestamp(num).weekday()]))
