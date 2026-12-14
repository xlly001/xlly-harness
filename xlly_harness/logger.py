"""结构化日志：级别、轮转、内存缓冲、可查询。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from .quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import os
import re
import json
import threading
import time
from datetime import datetime, timedelta
from collections import deque
from . import config


LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}
_LEVEL = os.environ.get("XLLY_LOG_LEVEL", "INFO").upper()
if _LEVEL not in LEVELS:
    _LEVEL = "INFO"

_LOG_DIR = os.path.join(config.ROOT_DIR, "logs")
# [P0-6 2026-11-13 修·导入期落盘] 原来这里 `os.makedirs(_LOG_DIR)` 且文件末尾
#   无条件 `info("logger 初始化完成")` —— 只要有任何一条路径 import logger（例如
#   `/audit` 全量扫描里惰性导入），数据根就凭空多出 `logs/xlly.log`。
#   `tests/audit_cli_test.py` 的只读自检因此红：扫描前后快照多了这一个文件。
#   现在导入期只算路径、不碰盘；建目录 / 清旧 / 打启动行都推迟到**第一次真正写日志**。
#   `_LOG_DIR` 仍在导入时确定（`tests/logger_handle_test.py` 依赖「先设 XLLY_DATA 再导入」）。
_INIT = {"done": False}
_INIT_LOCK = threading.RLock()

# 文件轮转：当前 + 最近 7 天
_MAX_SIZE = 5 * 1024 * 1024   # 5 MB
_KEEP_DAYS = 7

# 内存缓冲（供 API 快速查询）
_BUF = deque(maxlen=2000)
_BUF_LOCK = threading.Lock()


def _log_path():
    return os.path.join(_LOG_DIR, "xlly.log")


# ── 常驻写句柄 ────────────────────────────────
# [2026-10-05 性能修复] 原来每写一行日志都 `open(..., "a")` + write + close ——
# Windows 上实测 **3.2ms/行**，而日志在热路径上（每次事件发布、每次请求、每个工具调用）。
# 现在句柄常驻：只在首次写、或日志被轮转之后才重新打开。
# 每次写完 flush 一次（保留原来"立刻可见"的语义，代价远小于开关文件）。
_FH = {"path": None, "f": None}
_FH_LOCK = threading.Lock()


def _close_handle():
    """关掉常驻句柄。轮转前必须调用（Windows 不能重命名被打开的文件）。"""
    with _FH_LOCK:
        f = _FH.get("f")
        _FH["f"] = None
        _FH["path"] = None
    if f is not None:
        try:
            f.close()
        except Exception as _e:
            from .quiet import note as _qnote
            _qnote(_e, "logger:close")


def _ensure_dir():
    """建日志目录（[P0-6] 由导入期改到首次使用）。失败只记 quiet，不打断调用方。"""
    try:
        os.makedirs(_LOG_DIR, exist_ok=True)
    except OSError as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:ensure-dir")


def _bootstrap():
    """首次真正写日志时再落盘：建目录 → 清旧 → 打启动行。幂等、可重入安全。"""
    with _INIT_LOCK:
        if _INIT["done"]:
            return
        _INIT["done"] = True
        _ensure_dir()
        _cleanup_old()
        _write("INFO", "logger", "logger 初始化完成",
               {"level": _LEVEL, "file": _log_path()})


def _write_line(line):
    """把一行写进日志文件（复用句柄）。失败就丢弃句柄，下次重开。"""
    p = _log_path()
    with _FH_LOCK:
        if _FH["f"] is None or _FH["path"] != p:
            old = _FH.get("f")
            if old is not None:
                try:
                    old.close()
                except Exception as _e:
                    _qnote(_e, "logger.py:65")
            _FH["f"] = open(p, "a", encoding="utf-8")
            _FH["path"] = p
        _FH["f"].write(line + "\n")
        _FH["f"].flush()


def _rotate_if_needed():
    p = _log_path()
    if not os.path.exists(p):
        return
    try:
        if os.path.getsize(p) > _MAX_SIZE:
            # 关掉常驻句柄再改名：Windows 不能重命名被打开的文件
            _close_handle()
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            archived = os.path.join(_LOG_DIR, f"xlly-{stamp}.log")
            os.rename(p, archived)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:41")


def _cleanup_old():
    try:
        now = time.time()
        cutoff = now - _KEEP_DAYS * 86400
        for f in os.listdir(_LOG_DIR):
            if not f.startswith("xlly-") or not f.endswith(".log"):
                continue
            p = os.path.join(_LOG_DIR, f)
            try:
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)
            except Exception as _e:
                from .quiet import note as _qnote
                _qnote(_e, "logger:56")
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:58")


def _write(level, tag, msg, extra=None):
    if LEVELS.get(level, 20) < LEVELS.get(_LEVEL, 20):
        return
    _bootstrap()          # [P0-6] 延后的建目录/启动行；上面已按级别拦掉不该落盘的调用
    rec = {
        "ts": datetime.now().isoformat(timespec="milliseconds"),
        "level": level,
        "tag": tag or "general",
        "msg": redact(str(msg)),
    }
    if extra:
        # [0.28] extra 也可能夹带凭据（工具 args_preview 就是），逐个字符串过
        rec["extra"] = {k: (redact(v) if isinstance(v, str) else v)
                        for k, v in extra.items()}

    # 内存
    with _BUF_LOCK:
        _BUF.append(rec)

    # 文件
    try:
        _rotate_if_needed()
        line = json.dumps(rec, ensure_ascii=False)
        line = redact(line)          # [0.28] 落盘前最后一道：抹掉凭据
        _write_line(line)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:84")


# ── 公共接口 ─────────────────────────────────
def debug(msg, tag="general", **extra):
    _write("DEBUG", tag, msg, extra or None)

def info(msg, tag="general", **extra):
    _write("INFO", tag, msg, extra or None)

def warn(msg, tag="general", **extra):
    _write("WARN", tag, msg, extra or None)

def error(msg, tag="general", **extra):
    _write("ERROR", tag, msg, extra or None)


def log(msg):
    """兼容旧接口（原来只有 log）。"""
    info(msg, tag="general")


def format_entry(r):
    """把一条内存缓冲记录格式化成一行文本。

    [0.28 新增] 抽出来的原因：`tail()` 返回的是**字典列表**，而
    `ui.print_paged()` 需要的是**字符串**（它第一行就 text.splitlines()）。
    历史上 /log（无参数）与主菜单「最近日志」都把列表直接传了进去，
    必抛 AttributeError。格式化收在这里，避免第三处再写一遍再漏一次。
    """
    try:
        return (f"  {r.get('ts', '')} {r.get('level', '')} "
                f"[{r.get('tag', '')}] {r.get('msg', '')}")
    except Exception:                                   # noqa: BLE001
        return f"  {r!r}"


def tail_text(n=40, level=None):
    """最后 n 条日志的**文本**形式（直接可交给 print_paged）。"""
    rows = tail(n, level=level)
    if not rows:
        return "(空)"
    return "\n".join(format_entry(r) for r in rows)


def tail(n=40, level=None):
    """返回最后 n 条（供 /log 显示）。"""
    with _BUF_LOCK:
        items = list(_BUF)
    if level:
        min_lvl = LEVELS.get(level.upper(), 0)
        items = [x for x in items if LEVELS.get(x["level"], 0) >= min_lvl]
    return items[-n:]


def query(level=None, tag=None, since=None, limit=200):
    """查询日志（给 API）。"""
    with _BUF_LOCK:
        items = list(_BUF)
    if level:
        min_lvl = LEVELS.get(level.upper(), 0)
        items = [x for x in items if LEVELS.get(x["level"], 0) >= min_lvl]
    if tag:
        items = [x for x in items if x.get("tag") == tag]
    if since:
        items = [x for x in items if x["ts"] >= since]
    return items[-limit:]


def stats():
    """统计各 level 数量。"""
    with _BUF_LOCK:
        items = list(_BUF)
    from collections import Counter
    c = Counter(x["level"] for x in items)
    return {
        "total": len(items),
        "debug": c.get("DEBUG", 0),
        "info": c.get("INFO", 0),
        "warn": c.get("WARN", 0),
        "error": c.get("ERROR", 0),
        "level": _LEVEL,
        "file": _log_path(),
        "dir": _LOG_DIR,
    }


def set_level(level):
    global _LEVEL
    level = (level or "").upper()
    if level in LEVELS:
        _LEVEL = level
        info(f"日志级别切换到 {level}", tag="logger")
        return True
    return False


def get_level():
    return _LEVEL


def log_dir():
    return _LOG_DIR


def log_file():
    return _log_path()


def list_files():
    """列出所有日志文件。"""
    try:
        out = []
        for f in sorted(os.listdir(_LOG_DIR), reverse=True):
            if not f.endswith(".log"):
                continue
            p = os.path.join(_LOG_DIR, f)
            st = os.stat(p)
            out.append({
                "name": f,
                "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(),
            })
        return out
    except Exception:
        return []


def clear_buffer():
    with _BUF_LOCK:
        _BUF.clear()


# ── 密钥脱敏（0.28 新增）─────────────────────────────────────────────
# 为什么需要：data/secrets.toml 里存的是**明文** API key，而日志是"什么都能写"
# 的地方 —— 工具参数预览、模型思考正文、错误堆栈都可能夹带凭据。落盘前统一抹
# 一遍，比事后 grep 干净得多。
#
# 为什么不用内联 (?i)：`re.compile(r"...(?i)...")` 会抛
# `global flags not at the start of the expression`（标志位只能写在表达式开头）。
# 这里一律由 compile(..., re.IGNORECASE) 传，避免踩这个坑。
_REDACT_RULES = (
    # 1) Authorization: Bearer <token>
    (re.compile(r"(?P<head>\bauthorization\s*:\s*bearer)\s+[^\s\"',;]+",
                re.IGNORECASE), r"\g<head> ***"),
    # 2) sk-xxxx / adm-xxxx 这类前缀凭据（保留前缀，日志里仍能看出是哪类）
    (re.compile(r"\b(?P<pfx>sk|adm)-[A-Za-z0-9_\-]{4,}",
                re.IGNORECASE), r"\g<pfx>-***"),
    # 3) api_key=xxx / token: xxx / password=xxx / passwd=xxx / secret=xxx
    #    sep 允许 JSON 形态（"api_key": "xxx"）——键与冒号之间那个引号必须
    #    吃掉，否则 '{"api_key": "sk-..."}' 这种最常见的落盘形态会漏网。
    (re.compile(r"\b(?P<name>api[_-]?key|access[_-]?token|token|password|passwd|"
                r"secret)\b(?P<sep>\s*\"?\s*[=:]\s*\"?\s*)"
                r"(?P<val>[^\s\"',;\)\]\}]+)",
                re.IGNORECASE), r"\g<name>\g<sep>***"),
)

# 快速预筛：正文里连这些标记都没有就直接返回原串（热路径几乎零成本）
_REDACT_HINTS = ("sk-", "adm-", "bearer", "api_key", "apikey", "api-key",
                 "token", "secret", "password", "passwd")


def redact(text):
    """把文本里的凭据抹成 ***（纯函数，stdlib 正则，永不抛）。

    覆盖四类：`sk-...`、`adm-...`、`Authorization: Bearer ...`、
    `api_key|token|password|passwd|secret` 后跟 `=`/`:` 的值。
    认不出的原样返回 —— 宁可少抹，也不猜（猜错会把正常日志改成看不懂的样子）。
    """
    try:
        s = text if isinstance(text, str) else str(text)
    except Exception:
        return ""
    if not s:
        return s
    try:
        low = s.lower()
        if not any(h in low for h in _REDACT_HINTS):
            return s
        for pat, repl in _REDACT_RULES:
            s = pat.sub(repl, s)
        return s
    except Exception:
        return s


# ── 回合日志 turns-YYYYMMDD.jsonl（0.28 新增）────────────────────────
# 与主日志的分工：
#   主日志 = "跑起来发生了什么"（级别过滤 + 内存缓冲 + 轮转，给人看的）；
#   回合日志 = "这一轮能不能事后复盘"（思考正文 / 工具调用与结果摘要，
#             一条一行 JSON，不进内存缓冲、不受级别影响 —— 它是数据不是日志）。
# 设计取舍：
#   * 整条记录**序列化之后**再过 redact()，避免某个字段漏网；
#   * 句柄常驻 + 锁，沿用主日志那套（Windows 上每行开关文件要 3ms，见上文注释）；
#   * 按天分文件：日期一变路径就变，天然就是"Windows 安全的轮转"，不需要
#     rename（Windows 不能重命名/删除被打开的文件）；
#   * 所有异常一律吞掉 —— 日志坏了绝不能拖垮对话。
_TURN_FH = {"path": None, "f": None}
_TURN_LOCK = threading.Lock()
_PRUNE_ONCE = {"day": None}


def turn_file_path(day=None):
    """回合日志路径：`<log_dir>/turns-YYYYMMDD.jsonl`。

    day 可传 None（今天）、'20261008'、'2026-10-08' 或 date 对象。
    """
    if day is None or day == "":
        d = datetime.now().strftime("%Y%m%d")
    else:
        d = str(day).replace("-", "").replace("/", "")[:8]
    return os.path.join(log_dir(), "turns-%s.jsonl" % d)


def _close_turn_handle():
    """关掉回合日志常驻句柄（删除旧文件前必须调用，Windows 不能删打开中的文件）。"""
    with _TURN_LOCK:
        f = _TURN_FH.get("f")
        _TURN_FH["f"] = None
        _TURN_FH["path"] = None
    if f is not None:
        try:
            f.close()
        except Exception as _e:
            from .quiet import note as _qnote
            _qnote(_e, "logger:turn-close")


def _write_turn_line(line):
    """把一行写进当天的回合日志（复用句柄）。失败就丢弃句柄，下次重开。"""
    p = turn_file_path()
    with _TURN_LOCK:
        if _TURN_FH["f"] is None or _TURN_FH["path"] != p:
            old = _TURN_FH.get("f")
            if old is not None:
                try:
                    old.close()
                except Exception as _e:
                    _qnote(_e, "logger.py:371")
            d = os.path.dirname(p)
            if d:
                os.makedirs(d, exist_ok=True)
            _TURN_FH["f"] = open(p, "a", encoding="utf-8")
            _TURN_FH["path"] = p
        _TURN_FH["f"].write(line + "\n")
        _TURN_FH["f"].flush()


def _turn_day(name):
    """从 `turns-YYYYMMDD.jsonl` 解析日期；不合规范返回 None。"""
    try:
        return datetime.strptime(name[6:14], "%Y%m%d").date()
    except Exception:
        return None


def prune_turns(days=None):
    """删除超过保留期的回合日志，返回删除的文件数（永不抛）。

    days 缺省用 config.LOG_KEEP_DAYS。判据优先看**文件名里的日期**
    （turns-20261008.jsonl -> 2026-10-08），文件名不合规范才退回 mtime ——
    因为"哪一天的文件"就是文件名的语义，靠 mtime 会被拷贝/同步弄错。
    """
    removed = 0
    try:
        keep = config.LOG_KEEP_DAYS if days is None else days
        try:
            keep = max(0, int(keep))
        except (TypeError, ValueError):
            keep = max(0, int(getattr(config, "LOG_KEEP_DAYS", 14) or 14))
        d = log_dir()
        if not os.path.isdir(d):
            return 0
        cutoff = (datetime.now() - timedelta(days=keep)).date()
        # 先关句柄，否则当天的文件在 Windows 上删不掉(也只可能删到旧文件，没影响)
        _close_turn_handle()
        for f in os.listdir(d):
            if not (f.startswith("turns-") and f.endswith(".jsonl")):
                continue
            p = os.path.join(d, f)
            day = _turn_day(f)
            if day is None:
                try:
                    day = datetime.fromtimestamp(os.path.getmtime(p)).date()
                except Exception:
                    continue
            if day >= cutoff:
                continue
            try:
                os.remove(p)
                removed += 1
            except Exception as _e:
                from .quiet import note as _qnote
                _qnote(_e, "logger:prune-turns")
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:prune-turns")
    return removed


def _maybe_prune_turns():
    """每个进程每天最多自动清理一次（turn() 顺手调，不额外开线程/定时器）。"""
    try:
        today = datetime.now().strftime("%Y%m%d")
        if _PRUNE_ONCE.get("day") == today:
            return
        _PRUNE_ONCE["day"] = today
        prune_turns()
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:maybe-prune")


def turn(kind, **fields):
    """追加一条回合记录到 turns-YYYYMMDD.jsonl（一次一行 JSON，UTF-8）。

    返回 True/False 只表示"写没写"；调用方**不需要**处理异常 —— 内部全兜住，
    绝不阻塞、绝不抛出（这条日志在 agent 热路径上）。
    config.LOG_TURN_FILE 为 False 时直接跳过。
    整条记录（含所有字段）序列化后统一过 redact()，凭据不会落盘。
    """
    try:
        if not getattr(config, "LOG_TURN_FILE", True):
            return False
        rec = {"ts": datetime.now().isoformat(timespec="milliseconds"),
               "kind": str(kind)}
        rec.update(fields)
        try:
            line = json.dumps(rec, ensure_ascii=False, default=str)
        except Exception:
            # 字段里有不可序列化的东西：退化成一条能说明问题的记录，不丢线索
            line = json.dumps({"ts": rec["ts"], "kind": rec["kind"],
                               "error": "unserializable"},
                              ensure_ascii=False)
        line = redact(line)
        _maybe_prune_turns()
        _write_turn_line(line)
        return True
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:turn")
        return False


def list_turn_files():
    """列出回合日志文件（与 list_files 同形：name/size/mtime）。"""
    try:
        out = []
        for f in sorted(os.listdir(log_dir()), reverse=True):
            if not (f.startswith("turns-") and f.endswith(".jsonl")):
                continue
            p = os.path.join(log_dir(), f)
            st = os.stat(p)
            out.append({
                "name": f,
                "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(),
            })
        return out
    except Exception:
        return []


def turn_tail(n=20):
    """读回最近 n 条回合记录（先看今天的文件，没有就退回最近一个回合文件）。

    坏行不丢：原样包成 {"kind":"?","raw":...} 返回，宁可看见坏数据也不要静默跳过。
    """
    try:
        n = max(0, int(n or 0))
    except (TypeError, ValueError):
        n = 20
    if not n:
        return []
    try:
        p = turn_file_path()
        if not os.path.exists(p):
            files = list_turn_files()
            if not files:
                return []
            p = os.path.join(log_dir(), files[0]["name"])
        out = []
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    out.append({"kind": "?", "raw": ln[:200]})
        return out[-n:]
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "logger:turn-tail")
        return []


# [P0-6 2026-11-13] 启动清理与启动行不再在导入期执行（见 `_bootstrap`）：
# 导入 logger 不得在数据根落盘，否则任何惰性导入它的只读命令都会留下 logs/xlly.log。
