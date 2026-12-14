"""结构化数据工具：读取 / 路径查询 / 修改 / 格式转换。

通用 agent 的基础能力缺口——之前只有 create_csv/markdown，没有
「读懂并改写结构化数据」的手段。本模块补齐 JSON / TOML / CSV /
YAML 四类格式的读写与转换。

格式支持：
- JSON：标准库 json，始终可用
- TOML：标准库 tomllib 读；写出时递归生成嵌套表与 [[数组表]]；
  改写（data_set）只做**行级目标替换**以保留注释与结构，定位不到唯一行就
  明确拒绝，绝不整份重写后还报成功（tomllib 只读，没有保注释的写回库）
- CSV：标准库 csv
- YAML：依赖 pyyaml，缺失时优雅降级并给出安装命令

路径表达式（用于 query / set）：
  a.b[0].c     -> 先取键 a，再取键 b，取第 0 项，再取键 c
  [2].name     -> 顶层就是数组时直接取下标
  a["x.y"]     -> 键名含特殊字符时用引号
解析出的 tokens 是 [("key","a"),("idx",0),("key","c")]。
"""
import copy
import csv
import datetime as _dt
import io
import json
import os
import re
import shutil
import tempfile

from ..utils.io import save_text
from .read_lines import decode_text_bytes, encode_text_bytes
from .registry import tool


def _tomllib():
    """惰性拿 tomllib（[2026-11-09] 冷启动优化）。

    tomllib 会连带拉起它自己的解析器，实测给工具注册表冷启动加 ~8ms；
    只有真去读写 TOML 时才需要。3.10 及以下没有该模块，返回 None。
    """
    try:  # Python 3.11+
        import tomllib
        return tomllib
    except Exception:  # pragma: no cover
        return None

# ── 格式探测与读写 ──────────────────────────
_EXT = {
    ".json": "json",
    ".toml": "toml",
    ".csv": "csv",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".txt": "text",
}


def _guess_format(path, fmt=""):
    if fmt:
        return fmt.lower().lstrip(".")
    return _EXT.get(os.path.splitext(path)[1].lower(), "json")


def _yaml_available():
    try:
        import yaml  # noqa: F401
        return True
    except Exception:
        return False


def _load_yaml(text):
    import yaml
    return yaml.safe_load(text)


def _dump_yaml(obj):
    import yaml
    return yaml.safe_dump(obj, allow_unicode=True, sort_keys=False)


def _read_text(path):
    """读结构化文本文件，返回 (text, meta, err)。

    [2026-11-07] 不再硬编码 UTF-8：BOM/GBK/UTF-16 先探测再解码；二进制拒绝；
    含非法字节时按 U+FFFD 保留可读内容并在 meta 里记下"不可回写"。
    """
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return None, None, "读取失败：%s" % e
    text, meta = decode_text_bytes(raw, path)
    if text is None:
        return None, meta, ("疑似二进制文件（%d 字节，含 NUL），不是结构化文本"
                            % len(raw))
    return text, meta, ""


def _jsonl_hint(text):
    """JSON 解析失败时判断是否其实是 JSONL，给出可操作提示。"""
    lines = [x for x in str(text).splitlines() if x.strip()]
    if len(lines) < 2:
        return ""
    for line in lines:
        try:
            json.loads(line)
        except ValueError:
            return ""
    return ("；检测到 %d 行且每行都是合法 JSON —— 这是 JSONL，不是单个 JSON，"
            "请先转成数组（在首尾加 [ ] 并用逗号分隔）再读"
            % len(lines))


def _load_csv(text):
    """CSV -> (rows, err, notes)。列数不齐/表头重复时**明确报错**。

    此前用 csv.DictReader：多出的列被塞进 None 键（JSON 里显示成 "null"），
    少列静默变 None —— 两种都是"看起来成功、其实数据错了"。
    """
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r]  # 空行不是数据（与 DictReader 一致）
    if not rows:
        return [], None, ["CSV 只有空内容（无表头）"]
    header = rows[0]
    dup = sorted({h for h in header if header.count(h) > 1})
    if dup:
        return None, ("CSV 表头有重复列：%s（后一列会覆盖前一列，"
                      "请先改名）" % "、".join(dup)), []
    bad = []
    for i, row in enumerate(rows[1:], start=2):
        if len(row) != len(header):
            bad.append("第 %d 行 %d 列" % (i, len(row)))
    if bad:
        return None, ("CSV 列数不齐，拒绝猜对齐方式（表头 %d 列）：%s%s"
                      % (len(header), "；".join(bad[:5]),
                         "…共 %d 处" % len(bad) if len(bad) > 5 else "")), []
    data = [{h: row[k] for k, h in enumerate(header)} for row in rows[1:]]
    return data, None, []


def _load_data(text, fmt):
    """把文本按格式解析成 Python 对象。返回 (obj, err, notes)。"""
    fmt = fmt.lower()
    try:
        if fmt == "json":
            try:
                return json.loads(text), None, []
            except ValueError as e:
                return None, "解析失败（json）：%s%s" % (e, _jsonl_hint(text)), []
        if fmt == "toml":
            _tl = _tomllib()
            if _tl is None:
                return None, "当前 Python 无 tomllib，请用 3.11+", []
            return _tl.loads(text), None, []
        if fmt == "csv":
            return _load_csv(text)
        if fmt == "yaml":
            if not _yaml_available():
                return None, "缺少 pyyaml，请运行：pip install pyyaml", []
            return _load_yaml(text), None, []
        return text, None, []
    except Exception as e:
        return None, f"解析失败（{fmt}）：{e}", []


def _atomic_write_bytes(path, data):
    """tmp + fsync + replace 的字节原子写（保留非 UTF-8 原编码时用）。

    返回 (ok, why)；失败时盘上原文件保持不变。
    """
    d = os.path.dirname(path) or "."
    tmp = None
    try:
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-data-", dir=d)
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
                # 允许失败：临时文件清理失败不影响主流程
                pass


def _note_lines(notes, meta=None):
    """把编码/解析提示拼成输出前缀；没有提示时返回空串（成功输出不变）。"""
    items = list((meta or {}).get("notes") or []) + list(notes or [])
    if not items:
        return ""
    return "".join("注意：%s\n" % x for x in items)


# ── 路径表达式 ──────────────────────────────
def _parse_path(path):
    """把 a.b[0].c 解析成 tokens。抛 ValueError 表示语法错误。"""
    tokens = []
    i, n = 0, len(path)
    buf = ""
    while i < n:
        c = path[i]
        if c == ".":
            if buf:
                tokens.append(("key", buf))
                buf = ""
            i += 1
        elif c == "[":
            if buf:
                tokens.append(("key", buf))
                buf = ""
            j = path.find("]", i)
            if j < 0:
                raise ValueError("缺少 ]")
            inner = path[i + 1:j].strip()
            if inner.startswith(("'", '"')) and inner.endswith(inner[0]):
                tokens.append(("key", inner[1:-1]))
            else:
                try:
                    tokens.append(("idx", int(inner)))
                except ValueError:
                    tokens.append(("key", inner))
            i = j + 1
        elif c == '"' or c == "'":
            j = path.find(c, i + 1)
            if j < 0:
                raise ValueError("引号未闭合")
            buf += path[i + 1:j]
            i = j + 1
        else:
            buf += c
            i += 1
    if buf:
        tokens.append(("key", buf))
    if not tokens:
        raise ValueError("路径为空")
    return tokens


def _apply_path(obj, tokens):
    """按 tokens 逐层取值。返回 (值, 错误)。"""
    cur = obj
    for kind, val in tokens:
        if kind == "key":
            if isinstance(cur, dict) and val in cur:
                cur = cur[val]
            else:
                return None, f"键不存在：{val}"
        else:  # idx
            if isinstance(cur, (list, tuple)) and -len(cur) <= val < len(cur):
                cur = cur[val]
            else:
                return None, f"下标越界：{val}"
    return cur, None


def _set_path(obj, tokens, value):
    """按 tokens 就地写值。返回 (成功, 错误)。"""
    cur = obj
    for k, (kind, val) in enumerate(tokens):
        last = k == len(tokens) - 1
        if kind == "key":
            if not isinstance(cur, dict):
                return False, f"路径经过非字典节点：{val}"
            if last:
                cur[val] = value
                return True, None
            if val not in cur:
                cur[val] = {}
            cur = cur[val]
        else:
            if not isinstance(cur, list):
                return False, f"路径经过非数组节点：[{val}]"
            if not (-len(cur) <= val < len(cur)):
                return False, f"下标越界：[{val}]"
            if last:
                cur[val] = value
                return True, None
            cur = cur[val]
    return False, "空路径"


# ── 自动标量解析（query/set 的 value 传入时用）──
def _coerce(text):
    t = text.strip()
    if t.lower() in ("true", "false"):
        return t.lower() == "true"
    if t.lower() in ("null", "none"):
        return None
    try:
        return json.loads(t)
    except Exception:
        return text


def _dump(obj, fmt):
    fmt = fmt.lower()
    if fmt == "json":
        return json.dumps(obj, ensure_ascii=False, indent=2)
    if fmt == "yaml":
        if not _yaml_available():
            return json.dumps(obj, ensure_ascii=False, indent=2)
        return _dump_yaml(obj)
    if fmt == "toml":
        return _dump_toml(obj)
    return str(obj)


def _dump_toml(obj):
    """把 dict 写成合法 TOML：嵌套表与 [[数组表]] 递归展开。

    [2026-11-07 修] 旧实现只写一层：`[deep.sub]` 的子表被 `str(dict)` 写成
    字符串 `sub = "{'k': 'v'}"`，`[[items]]` 整段消失 —— 输出"成功"但语义已坏。
    现在按 TOML 语法递归；不支持的值（None / 混型数组 / 非表顶层）抛 ValueError，
    由调用方明确报错，绝不输出坏 TOML 冒充成功。
    """
    if not isinstance(obj, dict):
        raise ValueError("TOML 顶层必须是表（对象），当前是 %s"
                         % type(obj).__name__)
    lines = []
    _emit_toml_table(obj, [], lines)
    return ("\n".join(lines).rstrip() + "\n") if lines else ""


def _toml_key(k):
    s = str(k)
    if re.match(r"^[A-Za-z0-9_-]+$", s):
        return s
    return json.dumps(s, ensure_ascii=False)


def _is_table_array(v):
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) for x in v)


def _emit_toml_table(table, path, lines):
    """输出一张表：先标量，再子表 / 数组表（TOML 要求键值在子表头之前）。"""
    scalars = [(k, v) for k, v in table.items()
               if not isinstance(v, dict) and not _is_table_array(v)]
    for k, v in scalars:
        lines.append("%s = %s" % (_toml_key(k), _toml_val(v)))
    for k, v in table.items():
        if isinstance(v, dict):
            sub = path + [k]
            if lines and lines[-1] != "":
                lines.append("")
            lines.append("[%s]" % ".".join(_toml_key(x) for x in sub))
            _emit_toml_table(v, sub, lines)
        elif _is_table_array(v):
            sub = path + [k]
            for item in v:
                if lines and lines[-1] != "":
                    lines.append("")
                lines.append("[[%s]]" % ".".join(_toml_key(x) for x in sub))
                _emit_toml_table(item, sub, lines)


def _toml_val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, list):
        return "[" + ", ".join(_toml_val(x) for x in v) + "]"
    if v is None:
        raise ValueError("TOML 不支持 null（None）")
    if isinstance(v, dict):
        raise ValueError("TOML 值不能直接是内联表字典；请用嵌套表")
    return json.dumps(str(v), ensure_ascii=False)


# ── TOML 行级改写（保注释 / 保顺序 / 保未触及的结构） ────────────
_TOML_BARE_KEY = r'(?:[A-Za-z0-9_-]+|"(?:[^"\\]|\\.)*"|\'[^\']*\')'
_TOML_ASSIGN_RE = re.compile(
    r"^([ \t]*)(%s(?:[ \t]*\.[ \t]*%s)*)[ \t]*=[ \t]*(.*)$"
    % (_TOML_BARE_KEY, _TOML_BARE_KEY))
_TOML_TABLE_RE = re.compile(r"^[ \t]*(\[\[?)(.*?)(\]\]?)[ \t]*(?:#.*)?$")


def _unquote_toml_key(p):
    if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'":
        if p[0] == '"':
            return json.loads(p)
        return p[1:-1]
    return p


def _split_dotted_key(s):
    """`a.b."c.d"` -> ['a','b','c.d']；语法不完整抛 ValueError。"""
    parts, buf, quote, esc = [], "", "", False
    for ch in s:
        if quote:
            buf += ch
            if esc:
                esc = False
            elif ch == "\\" and quote == '"':
                esc = True
            elif ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
            buf += ch
        elif ch == ".":
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if quote:
        raise ValueError("键名引号未闭合")
    if buf.strip() or not parts:
        parts.append(buf.strip())
    out = []
    for p in parts:
        if not p:
            raise ValueError("键名为空（多余的点号）")
        out.append(_unquote_toml_key(p))
    return out


def _split_inline_comment(s):
    """把 `"值"  # 注释` 拆成 (值, 注释)；引号未闭合抛 ValueError。"""
    quote, esc = "", False
    for i, ch in enumerate(s):
        if quote:
            if esc:
                esc = False
            elif ch == "\\" and quote == '"':
                esc = True
            elif ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "#":
            return s[:i], s[i:]
    if quote:
        raise ValueError("值里的引号未闭合")
    return s, ""


def _toml_set_text(text, expected, tokens, value):
    """在 TOML 原文上只改一行，返回 (new_text, err)。

    支持：单行标量值（字符串 / 数字 / 布尔 / 日期）**整体替换**，行尾注释保留；
    不支持的形态（数组表内的键、数组/内联表/多行字符串、同一路径多处赋值）
    明确返回 err，由调用方拒绝写入。
    改完用 tomllib 重新解析并与预期对象逐项比对，任何不一致都不落地。
    """
    if any(kind != "key" for kind, _ in tokens):
        return None, ("路径含数组下标（如 items[0] / items.0）；TOML 的数组表 / "
                      "数组值没有稳定的一对一文本行，行级改写可能改错项")
    target = [v for _, v in tokens]
    try:
        newval = _toml_val(value)
    except ValueError as e:
        return None, str(e)
    lines = text.split("\n")
    section, in_aot, hits = [], False, []
    for idx, line in enumerate(lines):
        body, suffix = (line[:-1], "\r") if line.endswith("\r") else (line, "")
        st = body.strip()
        if not st or st.startswith("#"):
            continue
        m = _TOML_TABLE_RE.match(body)
        if m:
            try:
                section = _split_dotted_key(m.group(2).strip())
            except ValueError as e:
                return None, "第 %d 行表头无法解析：%s" % (idx + 1, e)
            in_aot = m.group(3) == "]]"
            continue
        if in_aot:
            continue   # [[数组表]]：同一键在每个元素里都有，无法唯一定位
        m = _TOML_ASSIGN_RE.match(body)
        if not m:
            continue
        try:
            key_parts = _split_dotted_key(m.group(2))
        except ValueError as e:
            return None, "第 %d 行键名无法解析：%s" % (idx + 1, e)
        if section + key_parts != target:
            continue
        try:
            oldval, comment = _split_inline_comment(m.group(3))
        except ValueError as e:
            return None, "第 %d 行：%s" % (idx + 1, e)
        v = oldval.strip()
        if not v:
            return None, "第 %d 行的赋值没有值，无法安全改写" % (idx + 1)
        if v[0] in "[{":
            return None, ("第 %d 行的值是数组 / 内联表（可能跨行），"
                          "行级改写无法保证不破坏后续行" % (idx + 1))
        if v.startswith(('"""', "'''")):
            return None, "第 %d 行是多行字符串，请手工编辑" % (idx + 1)
        hits.append((idx, suffix, m.group(1), m.group(2), comment.strip()))
    if not hits:
        return None, ("找不到与该路径对应的字面赋值行（可能位于 [[数组表]]、"
                      "内联表或多行值中）")
    if len(hits) > 1:
        return None, "同一路径命中 %d 处赋值，无法判断该改哪一处" % len(hits)
    idx, suffix, indent, key_text, comment = hits[0]
    lines[idx] = "%s%s = %s%s%s" % (indent, key_text, newval,
                                    (" " + comment) if comment else "", suffix)
    new_text = "\n".join(lines)
    _tl = _tomllib()
    if _tl is None:
        return None, "当前 Python 无 tomllib，无法校验改写结果"
    try:
        parsed = _tl.loads(new_text)
    except Exception as e:
        return None, "改写后 TOML 解析失败（已中止）：%s" % e
    got, err = _apply_path(parsed, tokens)
    if err or got != value:
        return None, "改写后目标值校验不一致（已中止，未写入）"
    if parsed != expected:
        return None, ("改写会改变目标以外的内容（已中止，未写入）："
                      "TOML 原文里可能有重复键或该值被其他写法覆盖")
    return new_text, ""


# ── 工具注册 ────────────────────────────────
@tool("data_read",
      "读取结构化数据文件（JSON/TOML/CSV/YAML），自动识别格式并格式化输出。"
      "参数 fmt 可强制指定格式；path 可省略扩展名推断。",
      {"path": {"type": "string"}, "fmt": {"type": "string"}}, ["path"])
def _data_read(path, fmt=""):
    if not os.path.isfile(path):
        return f"[错误] 文件不存在：{path}"
    f = _guess_format(path, fmt)
    text, meta, rerr = _read_text(path)
    if rerr:
        return f"[错误] {rerr}"
    obj, err, notes = _load_data(text, f)
    if err:
        return f"[错误] {err}"
    try:
        body = _dump(obj, "json" if f == "csv" else f)
    except (ValueError, TypeError) as e:
        return f"[错误] {f} 无法格式化输出：{e}"
    return (_note_lines(notes, meta) + f"格式：{f}\n" + body)


@tool("data_query",
      "用路径表达式查询结构化数据。source 可以是文件路径或 JSON 文本；"
      "path 形如 a.b[0].c。返回命中的值。",
      {"source": {"type": "string"}, "path": {"type": "string"},
       "fmt": {"type": "string"}},
      ["source", "path"])
def _data_query(source, path, fmt=""):
    meta = None
    if os.path.isfile(source):
        f = _guess_format(source, fmt)
        text, meta, rerr = _read_text(source)
        if rerr:
            return f"[错误] {rerr}"
        obj, err, notes = _load_data(text, f)
        if err:
            return f"[错误] {err}"
    else:
        obj, err, notes = _load_data(source, fmt or "json")
        if err:
            return f"[错误] {err}"
    try:
        tokens = _parse_path(path)
    except ValueError as e:
        return f"[错误] 路径语法：{e}"
    val, err = _apply_path(obj, tokens)
    if err:
        return f"[错误] {err}"
    body = _dump(val, "json") if isinstance(val, (dict, list)) else str(val)
    return _note_lines(notes, meta) + body


@tool("data_set",
      "修改 JSON/TOML 文件中的某个值并写回。path 形如 a.b[0].c，"
      "value 会自动识别布尔/数字/null，否则当字符串。原文件先备份。",
      {"path": {"type": "string"}, "key_path": {"type": "string"},
       "value": {"type": "string"}, "fmt": {"type": "string"}},
      ["path", "key_path", "value"])
def _data_set(path, key_path, value, fmt=""):
    if not os.path.isfile(path):
        return f"[错误] 文件不存在：{path}"
    f = _guess_format(path, fmt)
    if f not in ("json", "toml"):
        return f"[错误] 仅支持改写 json/toml，当前是 {f}"
    text, meta, rerr = _read_text(path)
    if rerr:
        return f"[错误] {rerr}"
    if meta.get("lossy"):
        return (f"[错误] 文件编码无法安全往返（{meta.get('bad', 0)} 个非法字节），"
                "写回会丢数据，已拒绝；请先把文件转成 UTF-8/GB18030")
    obj, err, notes = _load_data(text, f)
    if err:
        return f"[错误] {err}"
    try:
        tokens = _parse_path(key_path)
    except ValueError as e:
        return f"[错误] 路径语法：{e}"
    # 在副本上算出「预期结果」：TOML 改写后要用它做逐项比对；写入也以它为准。
    value_obj = _coerce(value)
    expected = copy.deepcopy(obj)
    ok, err = _set_path(expected, tokens, value_obj)
    if not ok:
        return f"[错误] {err}"
    if f == "toml":
        # TOML 没有标准的「保注释」写回库（tomllib 只读）。整份重写会丢注释、
        # [[数组表]] 与嵌套表结构，且旧实现会把子表写成字符串还报「已更新」。
        # 因此改为**行级只改目标那一行**；定位不到唯一行就明确拒绝，绝不改坏。
        new_text, terr = _toml_set_text(text, expected, tokens, value_obj)
        if terr:
            return ("[错误] 拒绝改写 TOML：%s。为避免丢注释 / 丢 [[数组表]] / "
                    "改写目标以外的内容，本次未做任何写入，原文件未改动。"
                    "请改用 apply_patch/edit_file 精确修改该行，或改 JSON/YAML。"
                    % terr)
    else:
        new_text = _dump(expected, f)
        if "\r\n" in text and "\r" not in new_text:
            new_text = new_text.replace("\n", "\r\n")   # 跟随原文件换行风格
    # 备份原文件：原样复制字节（不重编码），失败则中止写入
    bak = path + ".bak"
    try:
        shutil.copy2(path, bak)
    except OSError as e:
        return f"[错误] 备份失败，已中止写入（原文件未改动）：{e}"
    try:
        data = encode_text_bytes(new_text, meta)
    except ValueError as e:
        return f"[错误] 回写编码失败：{e}"
    wok, why = _atomic_write_bytes(path, data)
    if not wok:
        return f"[错误] 写入失败：{why}（原文件未改动，备份在 {bak}）"
    return f"已更新 {path} 的 {key_path}（原文件备份到 {bak}）"


@tool("data_convert",
      "结构化数据格式互转：json/toml/csv/yaml。src 源文件，to 目标格式，"
      "out 输出路径（省略则打印结果）。",
      {"src": {"type": "string"}, "to": {"type": "string"},
       "out": {"type": "string"}, "fmt": {"type": "string"}},
      ["src", "to"])
def _data_convert(src, to, out="", fmt=""):
    if not os.path.isfile(src):
        return f"[错误] 文件不存在：{src}"
    f = _guess_format(src, fmt)
    text, meta, rerr = _read_text(src)
    if rerr:
        return f"[错误] {rerr}"
    obj, err, notes = _load_data(text, f)
    if err:
        return f"[错误] {err}"
    prefix = _note_lines(notes, meta)
    to = str(to or "").lower().lstrip(".")
    if to == "csv":
        if not isinstance(obj, list):
            return "[错误] 转 CSV 需要顶层是数组（对象数组）"
        buf = io.StringIO()
        keys = sorted({k for row in obj if isinstance(row, dict)
                       for k in row})
        w = csv.DictWriter(buf, fieldnames=keys)
        w.writeheader()
        for row in obj:
            if isinstance(row, dict):
                w.writerow(row)
        text = buf.getvalue()
    elif to in ("json", "toml", "yaml"):
        if to == "yaml" and not _yaml_available():
            return "[错误] 缺少 pyyaml，请运行：pip install pyyaml"
        try:
            text = _dump(obj, to)
        except (ValueError, TypeError) as e:
            return f"[错误] 无法转换为 {to}：{e}（未写出任何文件）"
        if to == "toml":
            # 自校验：写出的 TOML 必须能被 tomllib 读回且与源数据语义一致。
            try:
                back = _tomllib().loads(text)
            except Exception as e:
                return f"[错误] 生成的 TOML 无法解析：{e}（已中止，未写出）"
            if back != obj:
                return ("[错误] 生成的 TOML 与源数据语义不一致（例如 null、"
                        "混型数组或非表顶层）；已中止，未写出任何文件")
    else:
        return f"[错误] 不支持的目标格式：{to}"
    if out:
        ok, why = save_text(out, text)
        if not ok:
            return f"[错误] 写入失败：{why}"
        return prefix + f"已转换 {src}（{f}）-> {out}（{to}）"
    return prefix + text
