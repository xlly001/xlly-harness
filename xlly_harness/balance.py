"""各平台余额查询：根据 BASE_URL / MODEL 自动识别厂商接口。"""

import json
import time
import urllib.request
import urllib.error
from . import config


# 厂商识别表：(URL 关键字, 名称, 余额接口路径, 字段路径)
def _ensure_config():
    """确保 config 已从 config.toml / secrets.toml 加载。"""
    try:
        from . import config as _cfg
        from . import config_loader
        if _cfg.BASE_URL == "https://api.openai.com/v1" and not _cfg.API_KEY:
            cfg = config_loader.load()
            _cfg.apply(cfg)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "balance:17")


_BAL_CACHE = {'ts': 0.0, 'result': None, 'ttl': 60.0, 'key': None}
#: 最近一次**查询成功**的余额。用于"这次超时/失败"时兜底显示上次的真值 ——
#: 掉成"查询失败"比"显示上一次的余额（标注陈旧）"更糟：前者看起来像功能坏了，
#: 后者是如实告知"这是 N 分钟前的数"。见 balance_note() 的 stale 分支。
_LAST_GOOD = {'result': None, 'ts': 0.0}

#: 后台刷新线程的"别堆积"闸门。
_REFRESHING = {'on': False}

# (URL 关键字, 名称, 余额接口路径, 字段路径)
# path=None 表示"该厂商没有公开余额接口"——要显式列出来，才能给出准确的说明，
# 而不是回落成别家的接口。
_PROVIDERS = [
    ("api.deepseek.com", "deepseek", "/user/balance", "balance_infos.0.total_balance"),
    ("api.moonshot.cn",  "moonshot", "/v1/users/me/balance", "data.available_balance"),
    ("api.siliconflow.cn", "siliconflow", "/v1/user/info", "data.balance"),
    ("api.siliconflow.com", "siliconflow", "/v1/user/info", "data.balance"),
    ("open.bigmodel.cn", "zhipu", "/api/paas/v4/user/info", "data.balance"),
    # 以下厂商确认没有（或未公开）余额接口，显式登记以便给出准确提示
    ("dashscope.aliyuncs.com", "qwen", None, None),
    ("api.openai.com",   "openai",  None, None),
    ("api.xiaomimimo.com", "xiaomi", None, None),
    ("api.minimax.io", "minimax", None, None),
    ("api.baichuan-ai.com", "baichuan", None, None),
    ("api.groq.com", "groq", None, None),
    ("api.x.ai", "xai", None, None),
    ("api.anthropic.com", "anthropic", None, None),
    ("generativelanguage.googleapis.com", "gemini", None, None),
    ("openrouter.ai", "openrouter", None, None),
]


def _detect_provider():
    """只按 base_url 判断厂商。

    [2026-09-30 修] 原来还有一条 "if 'deepseek' in model" 的兜底：按**模型名**
    猜厂商并直接去打 DeepSeek 的余额接口。用 OpenRouter 调
    deepseek/deepseek-chat 时 base_url 是 openrouter.ai，匹配不上任何条目，
    于是拿 OpenRouter 的 key 去请求 api.deepseek.com —— 必然 401，
    而且界面会显示一个来自别家的"余额"。
    模型名说明不了"这家的 key 能查哪家的余额"，这个兜底必须去掉。
    """
    _ensure_config()
    base = (getattr(config, "BASE_URL", "") or "").lower()
    for kw, name, path, field in _PROVIDERS:
        if kw in base:
            return name, path, field, base
    return "unknown", None, None, base


def _get_path(d, path):
    """按点号路径取值，支持 list 索引。"""
    cur = d
    for p in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(p)
        elif isinstance(cur, list) and p.isdigit():
            i = int(p)
            cur = cur[i] if 0 <= i < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def _kick_refresh(timeout=3):
    """后台刷一次余额（不阻塞调用方）。

    [2026-10-16 加] 渲染路径（状态栏/横幅/输入框）**永远不该联网**：
    余额是"几分钟前的数"完全够用，而同步查询在慢网络下会卡到 timeout。
    """
    if _REFRESHING.get('on'):
        return False
    _REFRESHING['on'] = True

    def _work():
        try:
            query_balance(timeout=timeout, force=True, allow_network=True)
        except Exception as _e:
            from .quiet import note as _qnote
            _qnote(_e, "balance:_kick_refresh")
        finally:
            _REFRESHING['on'] = False

    try:
        import threading
        threading.Thread(target=_work, name="xlly-balance-refresh",
                         daemon=True).start()
        return True
    except Exception as _e:                                        # noqa: BLE001
        _REFRESHING['on'] = False
        from .quiet import note as _qnote
        _qnote(_e, "balance:_kick_refresh:thread")
        return False


def query_balance(timeout=3, force=False, allow_network=True):
    """余额查询（带缓存）。

    [2026-09-30 修] 缓存必须**按厂商**分开。原来只有一个全局槽位，
    从 DeepSeek 切到 MiMo 之后 5 秒内仍会显示 DeepSeek 的余额
    ——这正是"不同模型和状态栏里的数对不上"的来源之一。

    [2026-10-16 修·实跑卡顿] 新增 `allow_network=False`（**渲染路径必须用它**）：
    只回缓存或"上次查到的真值"，同时**后台**刷新，绝不阻塞。
    原来状态栏三处都是 `query_balance(timeout=5)` 同步联网、而 TTL 只有 5 秒 ——
    于是**每次收尾都可能卡最多 5 秒**（网络一慢就非常明显）。
    现在：TTL 提到 60 秒，渲染路径永不联网。
    """
    now = time.time()
    name = _detect_provider()[0]
    if not allow_network:
        if _BAL_CACHE.get('result') and _BAL_CACHE.get('key') == name:
            return _BAL_CACHE['result']
        if _LAST_GOOD.get('result'):
            return _LAST_GOOD['result']            # 有历史真值就先用（标注陈旧靠 balance_note）
        _kick_refresh(timeout)                     # 没有就后台去取，这一拍如实说"还没取到"
        return {'provider': name, 'available': False, 'balance': None,
                'currency': 'CNY', 'error': '余额还在后台查询中'}
    if (not force
            and _BAL_CACHE.get('result')
            and _BAL_CACHE.get('key') == name
            and (now - _BAL_CACHE.get('ts', 0)) < _BAL_CACHE['ttl']):
        return _BAL_CACHE['result']
    r = _query_balance_impl(timeout=timeout)
    _BAL_CACHE['result'] = r
    _BAL_CACHE['ts'] = now
    # [2026-10-13 修·状态栏口径] 成功就记住真值，供下次超时时兜底。
    if isinstance(r, dict) and r.get("available"):
        _LAST_GOOD['result'] = dict(r)
        _LAST_GOOD['ts'] = now
    _BAL_CACHE['key'] = name
    return r


def _query_balance_impl(timeout=3):
    _ensure_config()
    """返回:
        {
          "provider": "deepseek",
          "available": True,
          "balance": 10.60,
          "currency": "CNY",
          "raw": {...},          # 接口原始返回
          "error": None,
        }
    """
    name, path, field, base = _detect_provider()
    out = {"provider": name, "available": False, "balance": None,
           "currency": "CNY", "raw": None, "error": None}
    if not path or not base:
        out["error"] = f"厂商 {name} 暂无公开余额接口"
        return out
    if not getattr(config, "API_KEY", ""):
        out["error"] = "API Key 未配置"
        return out
    url = base.rstrip("/") + path
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + config.API_KEY,
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        out["raw"] = data
        if isinstance(data, dict) and data.get("is_available") is False:
            out["error"] = "API Key 不可用"
            return out
        val = _get_path(data, field)
        if val is None:
            out["error"] = f"未从返回中解析出余额（字段路径：{field}）"
            return out
        try:
            out["balance"] = float(val)
        except (TypeError, ValueError):
            out["error"] = f"余额字段非数字：{val!r}"
            return out
        out["available"] = True
    except urllib.error.HTTPError as e:
        out["error"] = f"HTTP {e.code}：{e.reason}"
    except urllib.error.URLError as e:
        out["error"] = f"网络错误：{e.reason}"
    except Exception as e:
        out["error"] = f"{type(e).__name__}：{e}"
    return out


def fmt_line(bal=None):
    _ensure_config()
    """格式化一行用于状态栏：'¥10.60' / '无接口' / '查询失败'。

    [2026-09-30] 区分"没有余额接口"和"查询失败"：
    状态栏要照实说，不能笼统地显示 0.00（那会被读成"余额是零"）。
    """
    if bal is None:
        bal = query_balance()
    if bal.get("available"):
        sym = "¥" if bal.get("currency") == "CNY" else "$"
        return f"{sym}{bal['balance']:.2f}"
    return balance_note(bal)


def balance_note(bal=None):
    """一句话说明余额为什么没有数字。状态栏/工具都复用，口径一致。

    [2026-10-13 修·状态栏口径] 新增兜底：**这次失败但上次成功过**时，显示上次的
    真值并标注陈旧（如 `¥20.88*`），而不是掉成"查询失败"。
    为什么：这个接口在网络慢/限流时经常 2 秒内回不来（横幅/状态栏给的是
    `timeout=2`，而 fcli 给 5 秒），于是状态栏反复闪"查询失败"——用户会以为
    余额功能坏了或钱没了。显示"上次的余额 + 星号 + 多久前"既是真话又有用。
    """
    if bal is None:
        bal = query_balance()
    if bal.get("available"):
        sym = "¥" if bal.get("currency") == "CNY" else "$"
        return f"{sym}{bal['balance']:.2f}"
    prov = bal.get("provider") or "unknown"
    err = bal.get("error") or ""
    if prov == "unknown":
        return "未知厂商"
    if "暂无公开余额接口" in err:
        return "无接口"
    if "API Key 未配置" in err:
        return "未配 key"
    # 失败但有历史真值：显示它，并标出"这是旧的"
    lg = _LAST_GOOD.get("result")
    if isinstance(lg, dict) and lg.get("available"):
        sym = "¥" if lg.get("currency") == "CNY" else "$"
        age = int(max(0, time.time() - float(_LAST_GOOD.get("ts") or 0)))
        if age >= 60:
            age_txt = "%dm" % (age // 60)
        else:
            age_txt = "%ds" % age
        return f"{sym}{lg['balance']:.2f}*{age_txt}"
    return "查询失败"
