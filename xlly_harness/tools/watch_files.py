"""目录变更监控：快照 + 差分 + 定时守望。

[2026-10-10 新增] docs/WIN_TOOL_GAP.md 里 P3 的「文件监控」缺口。
原建议用 watchdog（新依赖），这里改用 stdlib 轮询实现 —— Termux 上少一个
依赖少一份麻烦，代码也短。

用途：改完代码看哪些文件动了；守着某个目录等产物落地。

[2026-11-07 修·三处「看不见 / 假成功」]
1. `watch_dir` 只比首尾两张快照：期间创建又删除的文件（编译中间产物、
   临时文件、落盘后立刻被 rename 的文件）在首尾两张快照里都不存在，
   于是「没有变化」—— 用户以为目录没动过。现改为全程按 0.5 秒轮询累计，
   并单独报出「瞬现」（期间出现又消失）这一类。
   能力边界写在返回文本里：轮询看不到存活时间短于一次扫描的文件，
   这**不是**假装能看见。
2. `dir_diff` 把 mtime 截断到整数秒、只比 size：同一秒内同尺寸的改写
   （改一个字、换一个同样长度的标识符）会漏报。现改用 `st_mtime_ns`
   全精度；快照文件名绑定目录（同一快照名拍两个目录不再互相覆盖），
   快照内容也记下目录，比对时目录对不上直接报错而不是拿错基线。
3. `dir_snapshot` 写盘失败只记一条静默 note，仍回「[ok] 已拍快照」——
   用户以为有基线，`dir_diff` 时才发现没有。现在写失败如实返回。
"""
import hashlib
import json
import os
import time

from .registry import tool


def _snap_dir():
    """快照目录：**数据根**下（便携布局里就在 U 盘上）。

    [2026-10-16 修·路径唯一事实源] 原来是模块级常量写死 `~/.xlly_harness/snapshots` ——
    便携布局下快照会落到宿主机主目录：拔盘走人就"没了"，还会污染别人的机器
    （本项目的原则是"数据跟着盘走"）。改为优先 `config.ROOT_DIR`，取不到才退回。
    """
    try:
        from .. import config as _c
        _r = getattr(_c, "ROOT_DIR", "")
        if _r:
            return os.path.join(_r, "snapshots")
    except Exception:                                            # noqa: BLE001
        pass
    return os.path.expanduser("~/.xlly_harness/snapshots")


_SKIP = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}

#: 守望时的轮询间隔（秒）。也是这台机器能看见的「最短生命期」下界：
#: 存活时间短于一次的扫描耗时的文件仍可能漏掉，返回文本里已如实说明。
_POLL = 0.5


def _walk(root):
    """遍历目录，返回 {绝对路径: (mtime_ns, size)}。

    [2026-11-07 修·秒级截断] 原来存 `int(st.st_mtime)`：同一秒内同尺寸的
    改写会得到完全相同的元组，`dir_diff` 判为「没变化」。`st_mtime_ns`
    在 NTFS / ext4 / f2fs 上都是纳秒级，能区分这种情况。
    """
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP]
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out[p] = (st.st_mtime_ns, int(st.st_size))
    return out


def _dir_key(directory):
    """目录指纹：用于把快照名绑定到目录（大小写/分隔符归一后再算）。"""
    root = os.path.normcase(os.path.abspath(str(directory)))
    return hashlib.sha1(root.encode("utf-8", "replace")).hexdigest()[:8]


def _snap_path(name, directory=None):
    """快照文件路径。

    `directory` 给了就把目录指纹拼进文件名：同名快照拍两个目录不再互相
    覆盖（旧实现里第二次拍会**静默覆盖**第一次，之后 `dir_diff` 拿错基线）。
    不给目录时保持旧的可读文件名，只用于诊断/兼容调用。
    """
    d = _snap_dir()
    os.makedirs(d, exist_ok=True)
    safe = "".join(c if (c.isalnum() or c in "_-") else "_" for c in str(name))
    base = safe or "default"
    if directory:
        base += "-" + _dir_key(directory)
    return os.path.join(d, base + ".json")


def _save_snap(name, data, directory=None):
    """写快照，返回 (ok, path, why)。写失败必须由调用方如实回报。"""
    p = _snap_path(name, directory)
    payload = {
        "dir": os.path.abspath(str(directory)) if directory else "",
        "files": {k: [int(v[0]), int(v[1])] for k, v in data.items()},
    }
    try:
        from ..utils.io import save_json
        ok, why = save_json(p, payload, backup=False)
    except Exception as e:                                       # noqa: BLE001
        return False, p, "%s: %s" % (type(e).__name__, e)
    if not ok:
        return False, p, str(why or "未知原因")
    return True, p, ""


def _load_snap(name, directory=None):
    """读快照，返回 (data, err)。

    data 为 None 时 err 说明原因（不存在 / 属于别的目录 / 版本过旧）。
    目录绑定是硬约束：拿错基线比没有基线更糟糕，因为结论看起来是对的。
    """
    p = _snap_path(name, directory)
    if not os.path.isfile(p):
        legacy = _snap_path(name)
        if legacy != p and os.path.isfile(legacy):
            return None, ("快照「%s」是旧格式（mtime 只有秒级、且未绑定目录），"
                          "已不再使用；请重新 dir_snapshot。" % name)
        return None, "没找到快照「%s」" % name
    try:
        with open(p, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:                                       # noqa: BLE001
        return None, "快照「%s」读不出来：%s" % (name, e)
    if not isinstance(raw, dict) or "files" not in raw:
        return None, "快照「%s」格式不对（缺 files 段），请重新 dir_snapshot。" % name
    recorded = str(raw.get("dir") or "")
    if directory and recorded and os.path.normcase(recorded) != os.path.normcase(
            os.path.abspath(str(directory))):
        return None, ("快照「%s」拍的是另一个目录（%s），不能拿来比 %s。"
                      % (name, recorded, os.path.abspath(str(directory))))
    try:
        return {k: (int(v[0]), int(v[1])) for k, v in (raw.get("files") or {}).items()}, ""
    except Exception as e:                                       # noqa: BLE001
        return None, "快照「%s」内容损坏：%s" % (name, e)


def _diff(old, new):
    """对比两份快照，返回 (新增, 删除, 修改) 三个排序后的路径列表。"""
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(k for k in (set(old) & set(new)) if old[k] != new[k])
    return added, removed, changed


def _lines(out, tag, items, path, limit=30):
    """把一类变化追加成文本行（带截断说明）。"""
    if not items:
        return
    out.append("  %s：" % tag)
    for k in items[:limit]:
        out.append("    %s" % os.path.relpath(k, path))
    if len(items) > limit:
        out.append("    …还有 %d 个（此处只列前 %d 个）" % (len(items) - limit, limit))


@tool("dir_snapshot",
      "给目录拍快照（记录每个文件的纳秒级修改时间与大小），存成具名快照供以后对比。"
      "参数 path 是目录，name 是快照名（默认 default）。同名快照按目录分别保存。",
      {"path": {"type": "string"}, "name": {"type": "string"}}, ["path"])
def dir_snapshot(path, name="default"):
    path = str(path or "").strip()
    if not os.path.isdir(path):
        return "[错误] 目录不存在：%s" % path
    name = name or "default"
    data = _walk(path)
    ok, p, why = _save_snap(name, data, path)
    if not ok:
        # [2026-11-07 修·假成功] 旧实现在这里只记一条 note 就回 "[ok] 已拍快照"，
        # 用户以为有基线，等 dir_diff 才发现压根没写进去。
        return ("[失败] 快照「%s」没写进磁盘：%s\n  目标路径：%s\n"
                "  目录内容已扫描完成（%d 个文件），但这份基线不可用 —— "
                "需要先解决写权限/磁盘空间再重拍。" % (name, why, p, len(data)))
    return "[ok] 已拍快照「%s」：%d 个文件\n  %s" % (name, len(data), p)


@tool("dir_diff",
      "把目录当前状态与之前拍的快照对比，列出新增 / 删除 / 修改的文件。"
      "参数 path 是目录，name 是快照名（默认 default），limit 限制每类条数。",
      {"path": {"type": "string"}, "name": {"type": "string"},
       "limit": {"type": "integer"}}, ["path"])
def dir_diff(path, name="default", limit=30):
    path = str(path or "").strip()
    if not os.path.isdir(path):
        return "[错误] 目录不存在：%s" % path
    name = name or "default"
    old, err = _load_snap(name, path)
    if old is None:
        hint = "；先调 dir_snapshot 拍一张。" if "没找到" in err else ""
        return "[!!] %s%s" % (err, hint)
    new = _walk(path)
    added, removed, changed = _diff(old, new)
    base = os.path.basename(os.path.abspath(path))
    if not (added or removed or changed):
        return "[ok] %s 与快照「%s」一致，没有变化（%d 个文件）" % (
            base, name, len(new))

    try:
        limit = max(1, int(limit or 30))
    except Exception:
        limit = 30
    out = ["[变更] %s 对比快照「%s」" % (base, name),
           "  新增 %d / 删除 %d / 修改 %d" % (len(added), len(removed),
                                             len(changed))]
    for tag, items in (("新增", added), ("删除", removed), ("修改", changed)):
        _lines(out, tag, items, path, limit)
    return "\n".join(out)


@tool("watch_dir",
      "守着目录若干秒，报告期间发生的所有文件变化（轮询实现，零依赖）。"
      "参数 path 是目录，seconds 是观察秒数（默认 15，上限 120）。",
      {"path": {"type": "string"}, "seconds": {"type": "integer"}}, ["path"])
def watch_dir(path, seconds=15):
    path = str(path or "").strip()
    if not os.path.isdir(path):
        return "[错误] 目录不存在：%s" % path
    try:
        secs = min(120, max(1, int(seconds or 15)))
    except Exception:
        secs = 15

    # [2026-11-07 修·首尾各一张快照] 旧实现只比 before/after：期间创建又删除
    # 的文件两头都不在，于是「没有变化」。现在全程轮询累计，并单独统计
    # 「瞬现」—— 观察期内在、结束时不在的路径。
    before = _walk(path)
    start = set(before)
    prev = before
    appeared = set()
    changed = set()
    transient = set()
    polls = 0
    deadline = time.time() + secs
    while time.time() < deadline:
        time.sleep(_POLL)
        cur = _walk(path)
        polls += 1
        cur_set, prev_set = set(cur), set(prev)
        appeared |= {k for k in (cur_set - prev_set) if k not in start}
        for k in prev_set - cur_set:
            if k in appeared:
                transient.add(k)
        changed |= {k for k in (prev_set & cur_set) if prev[k] != cur[k]}
        prev = cur

    after = prev
    added = sorted(appeared - transient)
    removed = sorted(start - set(after))
    transient = sorted(transient)
    changed = sorted(changed)
    base = os.path.basename(os.path.abspath(path))
    note = ("轮询间隔 %.1f 秒（共 %d 次扫描）：存活时间短于一次扫描的文件"
            "仍可能看不到" % (_POLL, polls))
    if not (added or removed or changed or transient):
        return ("[ok] 守望 %s %d 秒，没有捕获到变化。\n  说明：%s。"
                % (base, secs, note))
    out = ["[变更] 守望 %s %d 秒，捕获到变化：" % (base, secs),
           "  新增 %d / 删除 %d / 修改 %d / 瞬现 %d" % (
               len(added), len(removed), len(changed), len(transient))]
    for tag, items in (("新增", added),
                       ("瞬现（期间出现又消失）", transient),
                       ("删除", removed), ("修改", changed)):
        _lines(out, tag, items, path)
    out.append("  说明：%s。" % note)
    return "\n".join(out)
