import os, json, time, shutil

try:
    from xlly_harness.tools.registry import tool
except Exception:
    def tool(f):
        return f

try:
    from .. import config as _cfg
    DATA_DIR = _cfg.ROOT_DIR
except Exception:
    DATA_DIR = os.path.expanduser("~/.xlly_harness")
ZONE_DIR = os.path.join(DATA_DIR, "context_zones")
SPLIT_DIR = os.path.join(DATA_DIR, "context_splits")

os.makedirs(ZONE_DIR, exist_ok=True)
os.makedirs(SPLIT_DIR, exist_ok=True)


def _zone_path(name):
    safe = "".join(c for c in str(name) if c.isalnum() or c in "-_")
    return os.path.join(ZONE_DIR, safe + ".json")


@tool
def zone_save(name: str, content: str, tags: str = "") -> str:
    """把一段内容存入隔离区，不进入主上下文，避免污染对话"""
    if not name:
        return "name 不能为空"
    data = {
        "name": name,
        "tags": [t.strip() for t in tags.split(",") if t.strip()],
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "content": content,
    }
    from ..utils.io import save_json
    _ok, _why = save_json(_zone_path(name), data, backup=False)
    if not _ok:
        return "[!!] 隔离保存失败：%s" % _why
    return "已隔离保存: " + name + " (" + str(len(content)) + " 字符)"


@tool
def zone_load(name: str) -> str:
    """从隔离区读取内容，只有显式调用才进入上下文"""
    p = _zone_path(name)
    if not os.path.exists(p):
        return "隔离区没有: " + str(name)
    # [2026-10-18 修·坏档直接崩] 隔离区文件被写坏（或手工改坏）时，原来 json.load
    # 直接抛 JSONDecodeError 一路冒出工具层。工具应该**如实报告损坏**并给出可操作建议，
    # 而不是把异常甩给调用方（模型看到的是 traceback，用户看到的是工具失败）。
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("根节点不是对象")
    except Exception as _e:                                       # noqa: BLE001
        return ("[!!] 隔离区文件损坏：%s: %s\n     文件：%s\n"
                "     处理：删掉它（或改名留档）后重新 zone_save。" % (
                    type(_e).__name__, _e, p))
    return data.get("content", "")


@tool
def zone_list() -> str:
    """列出所有隔离区条目"""
    files = sorted(os.listdir(ZONE_DIR))
    if not files:
        return "隔离区为空"
    out = []
    for fn in files:
        p = os.path.join(ZONE_DIR, fn)
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            out.append("%s | %s | %d 字符 | %s" % (
                d.get("name"), d.get("created"), len(d.get("content", "")), ",".join(d.get("tags", []))))
        except Exception as e:
            out.append(fn + " | broken: " + str(e))
    return "\n".join(out)


@tool
def zone_delete(name: str) -> str:
    """删除指定隔离区条目"""
    p = _zone_path(name)
    if os.path.exists(p):
        os.remove(p)
        return "已删除: " + str(name)
    return "不存在: " + str(name)


def _guess_session_path():
    try:
        from xlly_harness import state
    except Exception:
        return None
    ws = getattr(state, "current_workspace", None) or getattr(state, "workspace", None)
    sid = getattr(state, "current_session", None) or getattr(state, "session", None) or getattr(state, "session_id", None)
    if ws and sid:
        return os.path.join(DATA_DIR, "sessions", str(ws), str(sid) + ".json")
    return None


@tool
def split_context(keep_recent: int = 10, force: bool = False) -> str:
    """上下文分离：把当前会话拆成历史摘要与最近若干轮，另存为独立文件，不动原文件除非 force=True"""
    path = _guess_session_path()
    if not path or not os.path.exists(path):
        return "拿不到当前会话文件，请手动传路径。猜测路径: " + str(path)
    # [2026-10-18 修·坏档直接崩] 会话文件坏掉时 json.load 会抛异常；这里如实报告，
    # 顺便把"文件在哪"说清楚，别让用户去猜。
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("根节点不是对象")
    except Exception as _e:                                       # noqa: BLE001
        return ("[!!] 会话文件读不了：%s: %s\n     文件：%s" % (
            type(_e).__name__, _e, path))
    msgs = data.get("messages") or data.get("history") or []
    if not isinstance(msgs, list) or not msgs:
        return "会话里没有 messages 列表，结构可能不同，键有: " + ",".join(list(data.keys()))
    k = int(keep_recent)
    old, recent = msgs[:-k] if k > 0 else msgs, msgs[-k:] if k > 0 else []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.splitext(os.path.basename(path))[0]
    new_path = os.path.join(SPLIT_DIR, base + "-split-" + stamp + ".json")
    summary = {
        "source": path,
        "split_at": stamp,
        "history_count": len(old),
        "recent_count": len(recent),
        "history": old,
        "recent": recent,
    }
    from ..utils.io import save_json
    _ok, _why = save_json(new_path, summary, backup=False)
    if not _ok:
        return "[!!] 分离写摘要失败：%s" % _why
    if force:
        shutil.copy2(path, path + ".bak_split")
        data["messages"] = recent
        data["_split_note"] = "trimmed to recent %d at %s" % (k, stamp)
        _ok2, _why2 = save_json(path, data, backup=False)
        if not _ok2:
            return "[!!] 分离写回失败：%s" % _why2
    return "分离完成\n历史 %d 条 / 最近 %d 条\n输出: %s\nforce=%s" % (len(old), len(recent), new_path, force)
