from ..ui import C, print_paged
from .. import config, logger
from . import logo


def show(status=None):
    print()
    print(logo.divider("="))
    print(f"  {C.BOLD}主菜单{C.RESET}")
    print(logo.divider("="))
    if status:
        print(f"  {C.DIM}会话{C.RESET} {C.GREEN}{status.get('session','?')}{C.RESET}   "
              f"{C.DIM}模型{C.RESET} {C.GREEN}{config.model_label(status.get('model','?'))}{C.RESET}")
        print(f"  {C.DIM}目录{C.RESET} {status.get('cwd','?')}")
        bat = status.get("battery")
        if bat is not None:
            color = C.RED if bat < 20 else (C.YELLOW if bat < 40 else C.GREEN)
            print(f"  {C.DIM}电量{C.RESET} {color}{bat}%{C.RESET}")
        print()
    print(f"  {C.CYAN}1{C.RESET}  开始对话")
    print(f"  {C.CYAN}2{C.RESET}  设置 Agent")
    print(f"  {C.CYAN}3{C.RESET}  查看配置")
    print(f"  {C.CYAN}4{C.RESET}  测试连接")
    print(f"  {C.CYAN}5{C.RESET}  查看日志")
    print(f"  {C.CYAN}6{C.RESET}  帮助")
    print(f"  {C.CYAN}q{C.RESET}  退出")
    print()
    try:
        ans = input(f"  {C.BOLD}选择{C.RESET} [Enter=1] > ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return "quit"
    if ans == "":
        return "chat"
    return {"1": "chat", "2": "setup", "3": "config", "4": "test",
            "5": "logs", "6": "help", "q": "quit"}.get(ans, "?")


def _kv(k, v):
    print(f"    {C.DIM}{k:<16}{C.RESET} {v if v is not None else '-'}")


def _mask(key):
    if not key:
        return "(未配置)"
    if len(key) <= 12:
        return key[:4] + "***"
    return key[:8] + "..." + key[-4:]


def show_config(cfg):
    print()
    print(logo.divider())
    print(f"  {C.BOLD}当前配置{C.RESET}")
    print(logo.divider())
    provider = cfg.get("provider", "openai")
    label = cfg.get("provider_label") or provider
    # [2026-10-04 修] 原来显示 "Provider openai"，看着像厂商叫 openai。
    # provider 是接口协议，厂商品牌看 model_meta.provider。
    _pk = str((cfg.get("model_meta") or {}).get("provider") or "")
    _pfx = f"（{_pk}，走 {provider} 兼容接口）" if (_pk and _pk != provider) else ""
    print(f"  {C.YELLOW}厂商{C.RESET}         {label}{_pfx}")
    if provider == "ollama":
        o = cfg.get("ollama", {})
        _kv("Base URL", o.get("base_url"))
        _kv("Model", config.model_label(o.get("model")))
    else:
        o = cfg.get("openai", {})
        _kv("API Key", _mask(o.get("api_key", "")))
        _kv("Base URL", o.get("base_url"))
        _kv("Model", config.model_label(o.get("model")))
        _kv("Vision Model", config.model_label(o.get("vision_model")))
    a = cfg.get("agent", {})
    print()
    print(f"  {C.YELLOW}Agent{C.RESET}")
    _kv("Max Steps", a.get("max_steps"))
    _kv("Shell Timeout", a.get("shell_timeout"))
    _kv("Confirm Shell", a.get("confirm_shell"))
    # [2026-10-05 修文案] 这个数比的是**历史消息条数**，不是轮数
    _kv("Compact 阈值(消息条数)", a.get("compact_threshold"))
    u = cfg.get("ui", {})
    print()
    print(f"  {C.YELLOW}UI{C.RESET}")
    _kv("分页", u.get("pager"))
    _kv("每页行数", u.get("pager_lines"))
    b = cfg.get("budget", {})
    print()
    print(f"  {C.YELLOW}预算{C.RESET}")
    _kv("每日上限", f"${b.get('daily_usd')}")
    print()


def test_connection(cfg):
    print()
    print(logo.divider())
    print(f"  {C.BOLD}连接测试{C.RESET}")
    print(logo.divider())
    provider = cfg.get("provider", "openai")
    if provider == "ollama":
        o = cfg.get("ollama", {})
        base, key, model = o.get("base_url", ""), "ollama", o.get("model", "")
    else:
        o = cfg.get("openai", {})
        base = o.get("base_url", "")
        key = o.get("api_key", "")
        model = o.get("model", "")
    print(f"  Base URL : {base or '(未配置)'}")
    print(f"  Model    : {config.model_label(model) if model else '(未配置)'}")
    print(f"  API Key  : {_mask(key)}")
    print()
    if not base or not model:
        print(f"  {C.RED}x 配置不完整{C.RESET}")
        return
    if provider != "ollama" and not key:
        print(f"  {C.RED}x API key 为空{C.RESET}")
        return
    print(f"  {C.DIM}测试中…{C.RESET}")
    try:
        import json
        import urllib.request
        import urllib.error
        import time as _t
        url = base.rstrip("/") + "/chat/completions"
        # [2026-09-29 fix] 配置里存正式名，连接测试也必须转成接口 id 再发
        body = json.dumps({"model": config.to_api_model(model),
                           "messages": [{"role": "user", "content": "ping"}],
                           "max_tokens": 5, "temperature": 0}).encode("utf-8")
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key or 'no-key'}"},
            method="POST")
        t0 = _t.time()
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))
        dt = int((_t.time() - t0) * 1000)
        reply = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        print(f"  {C.GREEN}OK 连接成功{C.RESET}  ({dt}ms)")
        print(f"  {C.DIM}模型回复：{(reply or '(空)')[:80]}{C.RESET}")
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", errors="replace")[:300]
        print(f"  {C.RED}x 失败 HTTP {e.code}{C.RESET}")
        print(f"  {C.DIM}{msg}{C.RESET}")
        if e.code == 401:
            print(f"  {C.YELLOW}检查 API key{C.RESET}")
        elif e.code == 404:
            print(f"  {C.YELLOW}检查 base_url 和 model 名{C.RESET}")
        elif e.code == 429:
            print(f"  {C.YELLOW}请求过频或余额不足{C.RESET}")
    except Exception as e:
        print(f"  {C.RED}x 失败：{e}{C.RESET}")
    print()


def show_logs():
    print()
    print(logo.divider())
    print(f"  {C.BOLD}最近日志{C.RESET}")
    print(logo.divider())
    # [0.28 fix] 同 commands.py 的 /log：tail() 返回列表，print_paged 要字符串。
    print_paged(logger.tail_text(30), 25, True)
    print()


def show_help():
    print()
    print(logo.divider())
    print(f"  {C.BOLD}帮助{C.RESET}")
    print(logo.divider())
    print(f"""
  {C.CYAN}主菜单{C.RESET}
    1  进入对话，/help 看斜杠命令
    2  设置 Agent（API key、模型、偏好）
    3  查看当前配置
    4  测试 API 连接
    5  查看日志
    q  退出

  {C.CYAN}首次使用{C.RESET}
    选 2 → 选 1 配置 API Key
    直接粘贴 key，会自动识别类型并填好 base_url 和模型。
""")


def battery_status():
    try:
        from ..tools.android import get_battery
        pct, _ = get_battery()
        return pct
    except Exception:
        return None
