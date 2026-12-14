"""插件状态清单（0.28 新增）：manifest 读取 + 启停 + 杂物清理。

为什么要这个模块
----------------
hotload 的外部插件契约只有一条：`PLUGIN_DIR/*.py` 就算插件。因此

  * 没有 manifest —— 界面上看到的是文件名，不知道版本/作者/说明；
  * 没有启停 —— 想让某个插件不生效，只能把文件删掉或挪走（用户不敢删）；
  * 目录会被杂物污染 —— 手改插件留下的 `.bak-1`、`__pycache__` 里的 `.pyc`、
    编辑器留下的 `.orig` 都和真插件混在一起，`/plugins` 列出来一堆噪音。

本模块提供三件事：
  1. `read_manifest()` 用 ast 静态解析模块级 `PLUGIN = {...}`，**从不执行插件代码**；
  2. `set_enabled()` 用 `<name>.py` <-> `<name>.py.disabled` 改名来真正启停
     （hotload 只扫 `*.py`，所以改名就是最硬的开关，改了立刻生效）；
  3. `prune_backups()` 把 `.bak*` / `.pyc` / `.orig` 搬进 `_backup/`。

清单文件 `<PLUGIN_DIR>/plugins.json`：

    {"schema": 1,
     "disabled": ["name", ...],
     "meta": {"name": {"version", "desc", "author",
                       "enabled_at", "disabled_at"}}}

它只是**记账**（谁在什么时候被关的、版本是多少），真正的开关是文件名。
两边不一致时以文件系统为准 —— 手工改名过的插件不会被清单"拉回去"。

落盘约定：FAT32（便携 U 盘）不支持硬链接，符号链接也不可靠，所以同目录
mkstemp + os.replace（FAT32 支持同卷改名，等价于原子替换）。

所有函数一律防御式实现：出错返回空值/失败元组，绝不把异常抛给 agent。
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
import os
import tempfile
import time

from . import config
from .quiet import note as _qnote

#: 清单 schema 版本。将来字段变更时用它做迁移判断。
SCHEMA = 1
#: 清单文件名（放在插件目录里，和插件同处一地，便携拷贝时一起走）
FILENAME = "plugins.json"
#: 杂物备份子目录
BACKUP_DIRNAME = "_backup"
#: 禁用态后缀。hotload 只吃 `*.py`，所以这个后缀就是开关本身。
DISABLED_SUFFIX = ".py.disabled"
#: 视为「杂物」的后缀/模式（UI 会用 stray=True 标出来）
STRAY_SUFFIXES = (".bak", ".pyc", ".orig")
STRAY_MARK = ".bak-"


# ── 插件签名（D4.5 插件信任）─────────────────────────────
# 背景：hotload 对 `*.py` 的契约是"有文件就加载、execute 执行"，等于插件目录里
# 任何被篡改/被投放的文件都会被直接执行。D4.5 给它加一道 HMAC-SHA256 门：
#   1. 配置 `[plugins] hmac_secret`（建议 32+ 随机字节 hex）后启用签名校验；
#   2. `sign_plugin()` 把插件源码的 HMAC 记进 plugins.json 的 `hmacs` 字段；
#   3. `verify_plugin()` 在 hotload 加载前校验——未签名/哈希不符一律拒绝加载
#      （fail-closed：拿不准就不执行），错误原因进 hotload 的 errors 列表。
# 没配 secret = 签名校验关闭（向后兼容：插件目录为空或用户未启用信任模型时
# 不做任何行为变化）。

def _hmac_secret():
    """签名密钥。未配置返回 None（= 不启用签名校验）。"""
    try:
        p = (config.CFG or {}).get("plugins", {}) or {}
        s = p.get("hmac_secret")
        return str(s).strip() if s else None
    except Exception:                                   # noqa: BLE001
        return None


def _hmac_hex(data: bytes, secret: str) -> str:
    """HMAC-SHA256 的 hex 摘要。"""
    return hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()


def sign_plugin(name):
    """给插件文件签名（HMAC 记入 plugins.json 的 hmacs 字段）。

    返回 (ok, msg)。无 secret 时返回 (False, 提示未启用)。
    只对**启用态**的 `<name>.py` 签名；文件不存在返回失败。
    """
    try:
        if not _hmac_secret():
            return False, "未配置 [plugins] hmac_secret，签名校验未启用"
        bad = _bad_name(name)
        if bad:
            return False, bad
        d = _dir()
        if not d:
            return False, "插件目录不可用"
        path = os.path.join(d, name + ".py")
        if not os.path.isfile(path):
            return False, f"没有启用态的插件 {name}（先启用它再签名）"
        with open(path, "rb") as f:
            data = f.read()
        digest = _hmac_hex(data, _hmac_secret())
        state = load_state()
        hmacs = state.get("hmacs")
        if not isinstance(hmacs, dict):
            hmacs = {}
        hmacs[str(name)] = digest
        state["hmacs"] = hmacs
        if not save_state(state):
            return False, "plugins.json 写入失败"
        return True, f"插件 {name} 已签名（SHA256-HMAC）"
    except Exception as e:                              # noqa: BLE001
        _qnote(e, "plugin_state:sign")
        return False, f"签名异常：{type(e).__name__}: {e}"


def verify_plugin(py_path):
    """加载前校验插件文件签名。返回 (ok, reason)。

    - 未配置 secret        -> (True, "")（兼容旧行为）
    - 无签名记录           -> (False, "未签名（先运行 plugin_sign）")
    - 哈希不符（篡改/过期） -> (False, "签名校验失败：文件与签名不匹配")
    任何异常（文件读不了等）一律按失败处理（fail-closed）。
    """
    secret = _hmac_secret()
    if not secret:
        return True, ""
    try:
        path = str(py_path)
        name = suggest_name(path)
        state = load_state()
        hmacs = state.get("hmacs")
        expected = (hmacs or {}).get(name)
        if not expected:
            return False, "未签名（先运行 plugin_sign）"
        with open(path, "rb") as f:
            data = f.read()
        got = _hmac_hex(data, secret)
        if not hmac.compare_digest(got, str(expected)):
            return False, "签名校验失败：文件与签名不匹配（疑似被篡改）"
        return True, ""
    except Exception as e:                              # noqa: BLE001
        _qnote(e, "plugin_state:verify")
        return False, f"签名校验异常：{type(e).__name__}: {e}"


# ── 路径与清单读写 ────────────────────────────────────────

def _dir():
    """插件目录。每次重新取 config.PLUGIN_DIR —— 测试会 monkeypatch 它。"""
    try:
        return config.PLUGIN_DIR
    except Exception:                                   # noqa: BLE001
        return ""


def state_path():
    """清单文件路径。目录取不到时返回空串。"""
    d = _dir()
    return os.path.join(d, FILENAME) if d else ""


def _atomic_write_json(path, data):
    """同目录 mkstemp -> fsync -> os.replace（FAT32 友好，无硬链接/无符号链接）。"""
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(prefix=".plugins-", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            try:
                f.flush()
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
        return True
    except Exception:                                   # noqa: BLE001
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def _empty_state():
    return {"schema": SCHEMA, "disabled": [], "meta": {}}


def load_state():
    """读清单。坏文件/不存在一律回退空清单（不抛）。"""
    path = state_path()
    if not path or not os.path.isfile(path):
        return _empty_state()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:                              # noqa: BLE001
        _qnote(e, "plugin_state:load")
        return _empty_state()
    if not isinstance(raw, dict):
        return _empty_state()
    dis = raw.get("disabled")
    meta = raw.get("meta")
    hmacs = raw.get("hmacs")
    return {
        "schema": SCHEMA,
        "disabled": [str(x) for x in dis if str(x).strip()]
                    if isinstance(dis, list) else [],
        "meta": dict(meta) if isinstance(meta, dict) else {},
        "hmacs": dict(hmacs) if isinstance(hmacs, dict) else {},
    }


def save_state(state):
    """写清单。返回 bool，失败不抛。"""
    path = state_path()
    if not path:
        return False
    if not isinstance(state, dict):
        state = _empty_state()
    dis = state.get("disabled")
    meta = state.get("meta")
    hmacs = state.get("hmacs")
    payload = {
        "schema": SCHEMA,
        "disabled": sorted({str(x) for x in dis}) if isinstance(dis, list) else [],
        "meta": meta if isinstance(meta, dict) else {},
        "hmacs": hmacs if isinstance(hmacs, dict) else {},
    }
    return _atomic_write_json(path, payload)


def _touch_meta(state, name, **fields):
    """更新某个插件的记账信息（不落盘，调用方决定何时 save）。"""
    meta = state.setdefault("meta", {})
    if not isinstance(meta, dict):
        meta = {}
        state["meta"] = meta
    ent = meta.get(name)
    if not isinstance(ent, dict):
        ent = {}
    ent.update({k: v for k, v in fields.items() if v is not None})
    ent["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    meta[name] = ent
    return ent


# ── manifest ──────────────────────────────────────────────

def read_manifest(py_path):
    """静态读模块级 `PLUGIN = {...}`，**不 import、不 exec**。

    做法：ast.parse -> 找顶层 Assign（名字是 PLUGIN）-> literal_eval 右值。
    语法错误、值不是字面量、没有这个变量，一律返回 {}。
    """
    try:
        with open(py_path, "r", encoding="utf-8", errors="replace") as f:
            src = f.read()
    except OSError:
        return {}
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {}
    except Exception as e:                              # noqa: BLE001
        _qnote(e, "plugin_state:manifest")
        return {}
    for node in tree.body:                              # 只要顶层
        targets = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        else:
            continue
        if value is None:
            continue
        named = any(isinstance(t, ast.Name) and t.id == "PLUGIN"
                    for t in targets)
        if not named:
            continue
        try:
            got = ast.literal_eval(value)
        except Exception:                               # noqa: BLE001
            return {}
        return dict(got) if isinstance(got, dict) else {}
    return {}


def suggest_name(path):
    """没有 manifest 时的名字兜底：文件名（去掉 .py / .py.disabled）。"""
    base = os.path.basename(str(path or "")).strip()
    for suf in (DISABLED_SUFFIX, ".py"):
        if base.endswith(suf):
            base = base[: -len(suf)]
            break
    return base or "?"


# ── 目录枚举 ──────────────────────────────────────────────

def _split_files():
    """把插件目录里的文件分成 启用/禁用/杂物 三类。

    返回 (entries, strays)；entries 里的字典是内部结构，list_plugins 再加工。
    """
    d = _dir()
    entries, strays = [], []
    if not d or not os.path.isdir(d):
        return entries, strays
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return entries, strays
    for fn in names:
        full = os.path.join(d, fn)
        try:
            if not os.path.isfile(full):
                continue
        except OSError:
            continue
        if _is_stray(fn):
            strays.append(_stat_entry(fn, full, None, stray=True,
                                      enabled=False))
            continue
        if fn.endswith(DISABLED_SUFFIX) and not fn.startswith("_"):
            entries.append(_stat_entry(fn[: -len(DISABLED_SUFFIX)], full,
                                       None, stray=False, enabled=False))
        elif fn.endswith(".py") and not fn.startswith("_"):
            entries.append(_stat_entry(fn[:-3], full, None, stray=False,
                                       enabled=True))
    return entries, strays


def _is_stray(filename):
    """是不是杂物（备份/字节码/编辑器残留）。"""
    low = filename.lower()
    if low.endswith(STRAY_SUFFIXES):
        return True
    return STRAY_MARK in low


def _stat_entry(name, full, manifest, stray, enabled):
    size, mtime = 0, 0.0
    try:
        st = os.stat(full)
        size, mtime = st.st_size, st.st_mtime
    except OSError:
        pass
    return {"name": name, "file": full, "manifest": manifest,
            "stray": bool(stray), "enabled": bool(enabled),
            "size": size, "mtime": mtime}


#: 与 hotload._PLUGIN_PREFIX 保持一致（插件模块名 = 前缀 + 文件名）。
#: 这里写死常量而不是 import hotload：避免为一个计数引入模块级依赖，
#: 也避免 hotload 出问题时连列表都打不开。
_PLUGIN_MODULE_PREFIX = "xlly_plugin_"


def _tool_count(name):
    """该插件当前注册了几个工具（未加载 -> 0）。有守卫，绝不抛。"""
    if not name:
        return 0
    try:
        from .tools import registry
        return len(registry.tools_of_module(_PLUGIN_MODULE_PREFIX + str(name)))
    except Exception:                                   # noqa: BLE001
        return 0


def list_plugins():
    """列出插件目录里的一切（含禁用与杂物）。任何情况下返回 list。"""
    try:
        entries, strays = _split_files()
    except Exception as e:                              # noqa: BLE001
        _qnote(e, "plugin_state:list")
        return []
    out = []
    for e in entries:
        try:
            e["manifest"] = read_manifest(e["file"])
            e["tools"] = _tool_count(e["name"]) if e["enabled"] else 0
            out.append(e)
        except Exception as e2:                         # noqa: BLE001
            _qnote(e2, "plugin_state:list.item")
    out.extend(strays)
    return out


def counts():
    """(启用数, 禁用数, 杂物数)。"""
    items = list_plugins()
    return (sum(1 for x in items if x.get("enabled")),
            sum(1 for x in items if not x.get("enabled")
                and not x.get("stray")),
            sum(1 for x in items if x.get("stray")))


# ── 启停 ──────────────────────────────────────────────────

def _bad_name(name):
    """返回拒绝原因，None 表示名字可用。路径穿越在这里一次性拦死。"""
    n = str(name or "").strip()
    if not n:
        return "插件名不能为空"
    if n != name:
        return "插件名首尾不能有空白"
    if "/" in n or "\\" in n:
        return "插件名不能包含路径分隔符"
    if ".." in n:
        return "插件名不能包含 .."
    if os.path.basename(n) != n:
        return "插件名不能是路径"
    if n.startswith("."):
        return "插件名不能以点开头"
    return None


def _find(name):
    """找到插件的当前文件名。返回 (启用?, 绝对路径) 或 (None, None)。"""
    d = _dir()
    if not d or not os.path.isdir(d):
        return None, None
    on = os.path.join(d, name + ".py")
    off = os.path.join(d, name + DISABLED_SUFFIX)
    if os.path.isfile(on):
        return True, on
    if os.path.isfile(off):
        return False, off
    return None, None


def set_enabled(name, enabled):
    """启用/禁用一个插件。返回 (ok, msg)。

    真正的开关是改名：
      启用 -> `<name>.py.disabled` 改回 `<name>.py`（hotload 下一轮就吃进来）
      禁用 -> `<name>.py` 改名为 `<name>.py.disabled`（文件还在，只是不加载）
    改完把结果记进 plugins.json（记账，不参与判定）。
    """
    try:
        bad = _bad_name(name)
        if bad:
            return False, bad
        d = _dir()
        if not d:
            return False, "插件目录不可用"
        cur, path = _find(name)
        if cur is None:
            return False, f"没有名为 {name} 的插件"
        want = bool(enabled)
        state = load_state()
        disabled = set(state.get("disabled") or [])
        # 顺手把 manifest 里的版本/说明记进清单（界面上不用再解析一遍插件源码）
        man = read_manifest(path) if os.path.isfile(path) else {}
        ver = str((man or {}).get("version") or "") or None
        desc = str((man or {}).get("desc") or "") or None
        if cur == want:
            # 幂等：文件状态已经是目标状态，只把清单对齐（手工改过名的情况）
            if want:
                disabled.discard(name)
            else:
                disabled.add(name)
            state["disabled"] = sorted(disabled)
            _touch_meta(state, name, version=ver, desc=desc,
                        enabled_at=(time.strftime("%Y-%m-%d %H:%M:%S")
                                    if want else None),
                        disabled_at=(None if want
                                     else time.strftime("%Y-%m-%d %H:%M:%S")))
            save_state(state)
            return True, (f"插件 {name} 本来就是"
                          f"{'启用' if want else '禁用'}状态")
        dst = (os.path.join(d, name + ".py") if want
               else os.path.join(d, name + DISABLED_SUFFIX))
        try:
            os.replace(path, dst)
        except OSError as e:
            return False, f"改名失败：{e}"
        if want:
            disabled.discard(name)
        else:
            disabled.add(name)
        state["disabled"] = sorted(disabled)
        _touch_meta(state, name, version=ver, desc=desc,
                    enabled_at=(time.strftime("%Y-%m-%d %H:%M:%S")
                                if want else None),
                    disabled_at=(None if want
                                 else time.strftime("%Y-%m-%d %H:%M:%S")))
        if not save_state(state):
            return True, (f"插件 {name} 已{'启用' if want else '禁用'}，"
                          f"但 plugins.json 写入失败（文件状态已生效）")
        return True, f"插件 {name} 已{'启用' if want else '禁用'}"
    except Exception as e:                              # noqa: BLE001
        _qnote(e, "plugin_state:set_enabled")
        return False, f"操作异常：{type(e).__name__}: {e}"


# ── 杂物清理 ──────────────────────────────────────────────

def prune_backups():
    """把 .bak* / .pyc / .orig 搬进 `<PLUGIN_DIR>/_backup/`。

    返回 (moved_count, dest_dir)。这是「搬走」不是「删除」——用户喊停时
    文件还在，只是不在插件目录里碍事。

    【注意】 本函数**不做确认**：调用方必须先用
    `safety.double_confirm.require_if_high_risk("plugin_prune", {})` 过闸门
    （它已在 classifier.FORCE_ASK_TOOLS 里）。
    """
    d = _dir()
    if not d or not os.path.isdir(d):
        return 0, ""
    dest = os.path.join(d, BACKUP_DIRNAME)
    moved = 0
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return 0, dest
    for fn in names:
        if not _is_stray(fn):
            continue
        src = os.path.join(d, fn)
        try:
            if not os.path.isfile(src):
                continue
            os.makedirs(dest, exist_ok=True)
            target = os.path.join(dest, fn)
            if os.path.exists(target):
                # 重名不覆盖：加时间戳后缀，避免把上一次的备份冲掉
                stamp = time.strftime("%Y%m%d-%H%M%S")
                target = os.path.join(dest, f"{fn}.{stamp}")
            os.replace(src, target)
            moved += 1
        except OSError as e:
            _qnote(e, "plugin_state:prune")
    return moved, dest
