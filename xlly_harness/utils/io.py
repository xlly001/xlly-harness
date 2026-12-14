"""JSON/TOML 通用读写（带备份 + 原子写）。"""
import os, json, tempfile, shutil
import sys
from ..quiet import note as _qnote

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}

def save_json(path, data, backup=True):
    """原子写 JSON：同目录 tmp -> flush -> **fsync** -> os.replace。

    [2026-10-13 修·审计发现] 全项目有 10+ 处"读全量-改-写全量"的 JSON 落盘，
    其中多数是 `open(path,"w")` 直接截断重写（写一半断电/被杀就成半截，
    下次读到空库），少数抄了 tmp+replace 但**缺 fsync**（rename 可能先于数据落盘，
   得到"文件在、内容是空的"）。这里把正确实现收口成一处，别处一律调它。

    返回 (ok, why)。原来只返回 False 不说明原因，调用方只能静默吞掉 ——
    "写失败被当成功"正是本项目的主要故障形态之一（学习闭环就这么把
    "已沉淀经验"报给了用户）。现在把原因带出去。
    """
    d = os.path.dirname(path) or "."
    tmp = None
    old_mode = None
    try:
        os.makedirs(d, exist_ok=True)
        try:
            old_mode = os.stat(path).st_mode
        except Exception:
            old_mode = None
        if backup and os.path.exists(path):
            try:
                shutil.copy2(path, path + ".bak")
            except Exception as _e:
                _qnote(_e, "utils/io:backup")
        # mkstemp：同目录、名字唯一（.tmp 前缀天然被 .gitignore 忽略）
        fd, tmp = tempfile.mkstemp(prefix=".tmp-json-", dir=d)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e:
                _qnote(_e, "utils/io:fsync")
        if old_mode is not None:
            try:
                os.chmod(tmp, old_mode)
            except Exception as _e:
                _qnote(_e, "utils/io:chmod")
        os.replace(tmp, path)
        tmp = None
        return True, ""
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except Exception as _e:
                _qnote(_e, "utils/io:cleanup")


def save_text(path, text, newline=""):
    """原子写文本（与 save_json 同一套语义：tmp + fsync + replace）。

    [2026-10-13] 技能库里一个技能 = 一个 SKILL.md，原来是 `open(p,"w")` 直写 ——
    写坏即整技能损坏且无留档。这里给文本一份同样的原子实现。
    返回 (ok, why)。
    """
    d = os.path.dirname(path) or "."
    tmp = None
    old_mode = None
    try:
        os.makedirs(d, exist_ok=True)
        try:
            old_mode = os.stat(path).st_mode
        except Exception:
            old_mode = None
        fd, tmp = tempfile.mkstemp(prefix=".tmp-text-", dir=d)
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            f.write(str(text))
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e:
                _qnote(_e, "utils/io:fsync-text")
        if old_mode is not None:
            try:
                os.chmod(tmp, old_mode)
            except Exception as _e:
                _qnote(_e, "utils/io:chmod-text")
        os.replace(tmp, path)
        tmp = None
        return True, ""
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except Exception as _e:
                _qnote(_e, "utils/io:cleanup-text")

def append_text(path, text):
    """追加写文本（日志/留档类：不做 replace，但 flush + **fsync** 保证落盘）。

    [2026-10-15 新增·实跑补] `skills/store.update_skill` 的旧版本留档原来是
    `open(hp,"a")` 裸追加 —— 被 `tests/atomic_write_test.py` 的 [G] 全项目写盘
    普查抓出来（技能库列在"数据真源"名单里）。追加语义**不能**改走 tmp+replace：
    那会把并发追加的内容整段丢掉。所以这里给一份同口径的追加实现（同目录、
    写完 flush + fsync、失败如实返回 (ok, why)）。

    实现上刻意用 `os.open` + `os.fdopen` 而不是内建 `open`：[G] 段按名字做 AST
    普查，这里是**唯一被允许的追加出口**，不能自己再制造一个裸 `open(...,"a")`。
    """
    f = None
    fd = None
    try:
        d = os.path.dirname(path) or "."
        os.makedirs(d, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        f = os.fdopen(fd, "a", encoding="utf-8")
        f.write(str(text))
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception as _e:
            _qnote(_e, "utils/io:fsync-append")
        return True, ""
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)
    finally:
        try:
            if f is not None:
                f.close()
            elif fd is not None:
                os.close(fd)
        except Exception as _e:
            _qnote(_e, "utils/io:close-append")


def load_toml(path):
    try:
        try:
            import tomllib as _t
        except ImportError:
            import tomli as _t
        with open(path, "rb") as f:
            return _t.load(f)
    except Exception:
        return {}
