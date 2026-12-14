from ..ui import C
from .. import config, config_loader, keys
from . import logo


def _mask(key):
    """脱敏显示 key。"""
    if not key:
        return "(未配置)"
    s = str(key)
    if len(s) <= 12:
        return s[:4] + "***"
    return s[:8] + "..." + s[-4:]


def _cur_provider():
    """当前生效的厂商 key。

    以 model_meta.provider 为准：所有 OpenAI 兼容端点写进配置时顶层
    provider 都是 openai，真正是哪一家只有 model_meta 知道。
    """
    try:
        cfg = config_loader.load()
        return ((cfg.get("model_meta") or {}).get("provider")
                or cfg.get("provider") or "openai")
    except Exception:
        return "openai"


def _reload(cfg):
    """菜单里直接改过配置后，重新读回来。

    [2026-09-30] 重要：mc.activate() 自己会 load+save 配置。如果菜单接着用
    手里的旧 cfg 去 save()，就会把 activate 写的改动整段覆盖掉
    （这个顺序坑在 models_catalog 里已经踩过一次）。
    所以凡是"直接落盘"的操作，返回前都要把 cfg 换成重新读出来的。
    """
    try:
        return config_loader.load()
    except Exception:
        return cfg


def wizard(cfg, first_run=False):
    dirty = False
    if first_run:
        print()
        print(f"  {C.YELLOW}首次运行，先配置 API Key{C.RESET}")
        cfg, changed = _setup_key(cfg)
        dirty = dirty or changed

    while True:
        print()
        print(logo.divider("="))
        print(f"  {C.BOLD}设置 Agent{C.RESET}")
        print(logo.divider("="))
        provider = cfg.get("provider", "openai")
        label = cfg.get("provider_label") or provider
        # [2026-10-04 修] 顶层 provider 只是接口协议，真正是哪家厂商
        # 看 model_meta.provider。原来只显示 label，用户去「全部设置」里
        # 看到 provider=openai 会以为配错了，这里把两者都说清楚。
        _pk = _cur_provider()
        _proto = f"（接口 {provider} 兼容）" if _pk and _pk != provider else ""
        print(f"  当前：{C.GREEN}{label}{C.RESET}   "
              f"模型 {C.GREEN}{_cur_model(cfg)}{C.RESET}"
              f"{C.DIM}{_proto}{C.RESET}")
        print(f"  {C.DIM}以下操作全在本地完成，不调用模型、不消耗 token{C.RESET}")
        print()
        print(f"  {C.CYAN}1{C.RESET}  配置 API Key（自动识别类型）")
        print(f"  {C.CYAN}2{C.RESET}  模型目录（浏览 / 搜索 / 切换）")
        print(f"  {C.CYAN}3{C.RESET}  厂商与 Key 管理（每家单独存）")
        print(f"  {C.CYAN}4{C.RESET}  自定义模型（增 / 删）")
        print(f"  {C.CYAN}5{C.RESET}  联网拉取该厂商最新模型")
        print(f"  {C.CYAN}6{C.RESET}  预设（参数套餐）")
        print(f"  {C.CYAN}7{C.RESET}  手动选择厂商（接口协议 / 品牌）")
        print(f"  {C.CYAN}8{C.RESET}  改 Base URL")
        print(f"  {C.CYAN}9{C.RESET}  预算 / 额度")
        print(f"  {C.CYAN}a{C.RESET}  Agent 参数（步数 / 上下文 / 工具输出）")
        print(f"  {C.CYAN}l{C.RESET}  agentlang 跨设备互联（agents 组增删 / 探活 / 群口令）")
        print(f"  {C.CYAN}e{C.RESET}  全部设置（覆盖所有配置项）")
        print(f"  {C.CYAN}g{C.RESET}  人格（切换 / 新建 / 编辑 / 删除）")
        print(f"  {C.CYAN}0{C.RESET}  切换 Logo 风格")
        print(f"  {C.CYAN}t{C.RESET}  测试当前连接")
        print(f"  {C.CYAN}s{C.RESET}  保存并返回")
        print(f"  {C.CYAN}q{C.RESET}  不保存返回")
        print()
        try:
            ch = input(f"  {C.BOLD}选择{C.RESET} > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return cfg
        if ch in ("s", ""):
            if dirty and config_loader.save(cfg):
                print(f"  {C.GREEN}OK 已保存到 {config_loader.CONFIG_PATH}{C.RESET}")
                config.apply(cfg)
            elif not dirty:
                print(f"  {C.DIM}无改动{C.RESET}")
            return cfg
        elif ch == "q":
            return cfg
        elif ch == "1":
            cfg, c = _setup_key(cfg); dirty = dirty or c
        elif ch == "2":
            # 直接在菜单里切换（本地完成，零 token）
            cfg, c = _pick_model(cfg); dirty = dirty or c
        elif ch == "3":
            cfg, c = _manage_provider_keys(cfg)
            cfg = _reload(cfg); dirty = False
        elif ch == "4":
            cfg, c = _custom_models(cfg)
            cfg = _reload(cfg); dirty = False
        elif ch == "5":
            cfg, c = _fetch_models_menu(cfg)
            cfg = _reload(cfg); dirty = False
        elif ch == "6":
            cfg, c = _apply_preset(cfg); dirty = dirty or c
        elif ch == "7":
            cfg, c = _choose_provider(cfg); dirty = dirty or c
        elif ch == "8":
            cfg, c = _edit_base_url(cfg); dirty = dirty or c
        elif ch == "9":
            cfg, c = _edit_budget(cfg); dirty = dirty or c
        elif ch == "a":
            cfg, c = _edit_agent_params(cfg); dirty = dirty or c
        elif ch == "l":
            # [2026-10-11 新增] agent's lang 的**名册管理**进设置菜单：
            # 上一版只有 `/agents` 命令 + 一个 peers 文本框，用户问
            # "为什么设置里面不能添加和管理 agent lang" —— 这就是补的那块。
            _agents_lang_menu(cfg)
        elif ch == "e":
            cfg, c = _all_settings(cfg); dirty = dirty or c
        elif ch == "g":
            _persona_menu(cfg)
        elif ch == "0":
            _edit_logo()
        elif ch == "t":
            config.apply(cfg)
            from .menu import test_connection
            test_connection(cfg)


# ══════════════════════════════════════════════
#  模型目录 / 厂商 / 自定义模型 / 预设
#  全部本地完成，不经过模型，零 token
# ══════════════════════════════════════════════

def _cur_provider_key(cfg):
    """当前生效厂商是否有可用 key（ollama 视为有）。"""
    from .. import models_catalog as mc
    pk = ((cfg.get("model_meta") or {}).get("provider")
          or cfg.get("provider") or "")
    if pk == "ollama":
        return pk, "ollama", True
    k, _u = config_loader.recall_provider_creds(pk)
    if not k:
        sec = cfg.get("openai") or {}
        k = str(sec.get("api_key") or "")
    return pk, k, bool(k)


def _pick_model(cfg):
    """浏览模型目录并切换。本地完成，不调用模型。"""
    from .. import models_catalog as mc
    pk = _cur_provider()
    print()
    print(logo.divider())
    print(f"  {C.BOLD}模型目录{C.RESET}")
    print(logo.divider())
    print(f"  {C.DIM}直接输入：编号切换 / 关键词搜索 / all 看全部厂商 / 0 返回{C.RESET}")
    _show_catalog(pk)
    try:
        ans = input(f"  {C.BOLD}选择{C.RESET} > ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return cfg, False
    if not ans or ans == "0":
        return cfg, False

    if ans.lower() == "all":
        entries = []
        for p2, label, _b, _h in mc.list_providers():
            for e in mc.all_models(p2):
                entries.append(e)
        return _pick_from(entries, cfg, f"全部厂商 {len(entries)} 个")
    if ans.isdigit():
        lst = mc.all_models(pk)
        i = int(ans) - 1
        if not (0 <= i < len(lst)):
            print(f"  {C.RED}编号超范围（当前厂商 {len(lst)} 个）{C.RESET}")
            return cfg, False
        return _activate_with_key(lst[i], cfg)
    # 关键词
    hits = mc.find(ans)
    if not hits:
        print(f"  {C.RED}没找到 {ans}{C.RESET}")
        print(f"  {C.DIM}新模型可以选 5 联网拉取，或选 4 自定义模型{C.RESET}")
        return cfg, False
    if len(hits) == 1:
        return _activate_with_key(hits[0], cfg)
    return _pick_from(hits, cfg, f"匹配 {ans} 的 {len(hits)} 个")


def _show_catalog(pk):
    from .. import models_catalog as mc
    info = mc.provider_info(pk)
    lst = mc.all_models(pk)
    print(f"\n  {C.BOLD}{info.get('label', pk)}{C.RESET} "
          f"{C.DIM}({pk})，{len(lst)} 个{C.RESET}")
    if not lst:
        print(f"    {C.DIM}(目录为空，选 5 联网拉取或 4 自定义){C.RESET}")
        return
    cur = (mc.current() or ("", "", ""))[1]
    for i, e in enumerate(lst, 1):
        mark = f"{C.GREEN}*{C.RESET}" if e.id == cur or e.name == cur else " "
        tags = []
        if e.vision:
            tags.append("视觉")
        if e.source == "custom":
            tags.append("自定义")
        elif not e.verified:
            tags.append("参考值")
        ctx = mc.fmt_ctx(e.ctx)
        line = f"    {mark}{C.CYAN}{i:>2}{C.RESET}  {e.name:<28} {C.DIM}{ctx}{C.RESET}"
        if tags:
            line += f"  {C.DIM}[{'/'.join(tags)}]{C.RESET}"
        print(line)
        if e.note:
            print(f"         {C.DIM}{e.note}{C.RESET}")


def _pick_from(entries, cfg, title):
    print(f"\n  {C.BOLD}{title}{C.RESET}")
    for i, e in enumerate(entries, 1):
        print(f"    {C.CYAN}{i:>3}{C.RESET}  {e.name}  {C.DIM}"
              f"[{e.provider}] id={e.id}{C.RESET}")
    try:
        ans = input("  选择编号（0 返回）> ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not ans.isdigit() or ans == "0":
        return cfg, False
    i = int(ans) - 1
    if not (0 <= i < len(entries)):
        return cfg, False
    return _activate_with_key(entries[i], cfg)


def _activate_with_key(entry, cfg):
    """切到某模型；目标厂商没有 key 时当场索要。

    这是"用户只需要对应 key"的落地：选完模型立刻问 key，不用另找地方填。
    """
    from .. import models_catalog as mc
    pk = entry.provider or "custom"
    info = mc.provider_info(pk)
    k, _u = config_loader.recall_provider_creds(pk)
    need_key = (pk != "ollama")
    if need_key and not k:
        sec = cfg.get("openai") or {}
        # 只有当当前生效的就是同一家时才沿用现存 key，避免把 A 家的 key
        # 发给 B 家（那会 401，而且看起来像"key 错了"，很难查）
        cur_pk = (cfg.get("model_meta") or {}).get("provider")
        if cur_pk == pk and sec.get("api_key"):
            k = sec["api_key"]
    if need_key and not k:
        print()
        print(f"  {C.YELLOW}{info.get('label', pk)} 还没有 API Key{C.RESET}")
        print(f"  {C.DIM}{info.get('key_hint') or '去控制台申请'}{C.RESET}")
        print(f"  {C.DIM}留空则先切过去，之后再补 key（补之前调用会失败）{C.RESET}")
        try:
            k = input(f"  {C.BOLD}Key{C.RESET} > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return cfg, False

    ok, msg = mc.activate(entry, provider=pk,
                          api_key=(k if k else ""))
    if not ok:
        print(f"  {C.RED}{msg}{C.RESET}")
        return cfg, False
    try:
        config.apply(config_loader.load())
        config.refresh_model_ids()
    except Exception as e:
        print(f"  {C.YELLOW}配置已写，热加载失败：{e}（重启生效）{C.RESET}")
    print(f"  {C.GREEN}OK {msg}{C.RESET}")
    if need_key and not k:
        print(f"  {C.YELLOW}提醒：还没填 key，调用会 401。"
              f"进设置选 3 补上即可。{C.RESET}")
    return _reload(cfg), False


def _manage_provider_keys(cfg):
    """按厂商查看 / 设置 key。key 存 secrets.toml，切换时自动回填。"""
    from .. import models_catalog as mc
    while True:
        print()
        print(logo.divider())
        print(f"  {C.BOLD}厂商与 Key{C.RESET}")
        print(logo.divider())
        provs = mc.list_providers()
        for i, (pk, label, base, hint) in enumerate(provs, 1):
            k, _u = config_loader.recall_provider_creds(pk)
            have = f"{C.GREEN}已配置{C.RESET}" if k else f"{C.DIM}未配置{C.RESET}"
            print(f"    {C.CYAN}{i:>2}{C.RESET}  {label:<22} {have}")
        print(f"    {C.CYAN} 0{C.RESET}  返回")
        print(f"  {C.DIM}选一个厂商去设置 / 清除它的 key{C.RESET}")
        try:
            ans = input("  选择 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return cfg, False
        if not ans or ans == "0":
            return cfg, False
        if not ans.isdigit():
            continue
        i = int(ans) - 1
        if not (0 <= i < len(provs)):
            continue
        pk, label, base, hint = provs[i]
        k, u = config_loader.recall_provider_creds(pk)
        print()
        print(f"  {C.BOLD}{label}{C.RESET}")
        print(f"    Base URL : {base or '(需自己填)'}")
        print(f"    当前 key : {_mask(k) if k else '(未配置)'}")
        if hint:
            print(f"    申请     : {C.DIM}{hint}{C.RESET}")
        print(f"  {C.DIM}粘贴新 key 覆盖 / 输 - 清除 / 留空返回{C.RESET}")
        try:
            v = input("  Key > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return cfg, False
        if not v:
            continue
        if v == "-":
            from .. import config_loader as _cl
            _cl.remember_provider_creds(pk, api_key=" ", base_url=base)
            d = _cl.load()
            slot = ((d.get(_cl.PROVIDER_CREDS_SECTION) or {}).get(pk) or {})
            slot.pop("api_key", None)
            _cl.save(d)
            print(f"  {C.GREEN}OK 已清除 {label} 的 key{C.RESET}")
        else:
            ok = config_loader.remember_provider_creds(pk, api_key=v, base_url=base)
            print(f"  {C.GREEN}OK 已保存 {label} 的 key{C.RESET}" if ok
                  else f"  {C.RED}保存失败{C.RESET}")
        # 如果改的正是当前生效厂商，同步进 [openai] 立即生效
        cur_pk = (config_loader.load().get("model_meta") or {}).get("provider")
        if cur_pk == pk:
            d = config_loader.load()
            nk, nu = config_loader.recall_provider_creds(pk)
            if nk or v == "-":
                d.setdefault("openai", {})["api_key"] = nk
                config_loader.save(d)
                config.apply(config_loader.load())
                print(f"  {C.DIM}当前模型用的就是这家，已立即生效{C.RESET}")


def _custom_models(cfg):
    """增 / 删自定义模型。"""
    from .. import models_catalog as mc
    while True:
        print()
        print(logo.divider())
        print(f"  {C.BOLD}自定义模型{C.RESET}")
        print(logo.divider())
        cust = mc.custom_models()
        if cust:
            for i, e in enumerate(cust, 1):
                print(f"    {C.CYAN}{i:>2}{C.RESET}  {e.name}  "
                      f"{C.DIM}id={e.id} [{e.provider}]{C.RESET}")
        else:
            print(f"    {C.DIM}(还没有自定义模型){C.RESET}")
        print()
        print(f"    {C.CYAN}a{C.RESET}  添加新的")
        print(f"    {C.CYAN}d{C.RESET}  删除一个")
        print(f"    {C.CYAN}0{C.RESET}  返回")
        try:
            ans = input("  选择 > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return cfg, False
        if not ans or ans == "0":
            return cfg, False
        if ans == "a":
            def _ask(label, default=""):
                try:
                    v = input(f"    {label}"
                              f"{f' [{default}]' if default else ''} > ").strip()
                except (EOFError, KeyboardInterrupt):
                    return ""
                return v or default
            name = _ask("显示名（给人看，如 我的中转）")
            if not name:
                continue
            mid = _ask("接口 id（真正发出去的值，如 gpt-4o-mini）")
            if not mid:
                print(f"  {C.RED}接口 id 必填{C.RESET}")
                continue
            prov = _ask("归到哪个厂商（默认 custom）", "custom")
            base = _ask("Base URL（留空=用该厂商默认）")
            ctxs = _ask("上下文 token（可留空）")
            try:
                ctx = int(ctxs) if ctxs else 0
            except ValueError:
                ctx = 0
            vis = _ask("支持图片输入？(y/N)").lower() in ("y", "yes")
            ok, msg = mc.save_custom(name=name, model_id=mid, provider=prov,
                                     base_url=base, ctx=ctx, vision=vis)
            print(f"  {C.GREEN}{msg}{C.RESET}" if ok
                  else f"  {C.RED}{msg}{C.RESET}")
            if ok:
                print(f"  {C.DIM}现在可以在「模型目录」里切过去{C.RESET}")
        elif ans == "d":
            if not cust:
                continue
            try:
                w = input("    删哪个（编号）> ").strip()
            except (EOFError, KeyboardInterrupt):
                continue
            if not w.isdigit():
                continue
            j = int(w) - 1
            if not (0 <= j < len(cust)):
                continue
            e = cust[j]
            try:
                yn = input(f"    确认删除 {e.name}？(y/N) ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                continue
            if yn in ("y", "yes"):
                ok, msg = mc.delete_custom(e.alias)
                print(f"  {C.GREEN}{msg}{C.RESET}" if ok
                      else f"  {C.RED}{msg}{C.RESET}")


def _fetch_models_menu(cfg):
    """用已存的 key 去厂商 GET /models，拉真实列表。本地发起，不经过模型。"""
    from .. import models_catalog as mc
    pk = _cur_provider()
    info = mc.provider_info(pk)
    k, _u = config_loader.recall_provider_creds(pk)
    if not k and pk != "ollama":
        sec = cfg.get("openai") or {}
        if (cfg.get("model_meta") or {}).get("provider") == pk:
            k = str(sec.get("api_key") or "")
    if not k and pk != "ollama":
        print(f"  {C.RED}{info.get('label', pk)} 还没有 key，先去 3 里配{C.RESET}")
        return cfg, False
    base = info.get("base_url") or (cfg.get("openai") or {}).get("base_url")
    print(f"  {C.DIM}拉取 {base}/models ...{C.RESET}")
    ok, res = mc.fetch_models(pk, k or "ollama", base)
    if not ok:
        print(f"  {C.RED}失败：{res}{C.RESET}")
        print(f"  {C.DIM}有些厂商不开放 /models 接口，那就只能用内置目录"
              f"或 4 自定义模型{C.RESET}")
        return cfg, False
    print(f"  {C.GREEN}拉到 {len(res)} 个模型{C.RESET}（接口亲自返回，比内置目录可信）")
    print()
    for i, e in enumerate(res, 1):
        print(f"    {C.CYAN}{i:>3}{C.RESET}  {e.name}  {C.DIM}id={e.id}{C.RESET}")
    print()
    print(f"  {C.DIM}直接输编号切过去；0 返回{C.RESET}")
    try:
        ans = input("  选择 > ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not ans.isdigit() or ans == "0":
        return cfg, False
    i = int(ans) - 1
    if not (0 <= i < len(res)):
        return cfg, False
    return _activate_with_key(res[i], cfg)


def _apply_preset(cfg):
    """应用参数预设（来自 DEFAULTS 里的 PRESETS）。"""
    from .. import config_loader as _cl
    presets = getattr(_cl, "PRESETS", {}) or {}
    if not presets:
        print(f"  {C.DIM}没有可用预设{C.RESET}")
        return cfg, False
    print()
    print(logo.divider())
    print(f"  {C.BOLD}预设{C.RESET}")
    print(logo.divider())
    keys_l = list(presets.items())
    cur = cfg.get("current_preset") or ""
    for i, (k, p) in enumerate(keys_l, 1):
        mark = f"{C.GREEN}*{C.RESET}" if k == cur else " "
        print(f"    {mark}{C.CYAN}{i}{C.RESET}  {p.get('label', k)}")
        print(f"       {C.DIM}{p.get('desc', '')}{C.RESET}")
    print(f"    {C.CYAN}0{C.RESET}  返回")
    try:
        ans = input("  选择 > ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not ans.isdigit() or ans == "0":
        return cfg, False
    i = int(ans) - 1
    if not (0 <= i < len(keys_l)):
        return cfg, False
    name, preset = keys_l[i]
    for sec, vals in preset.items():
        if not isinstance(vals, dict):
            continue
        tgt = cfg.setdefault(sec, {})
        tgt.update(vals)
    cfg["current_preset"] = name
    print(f"  {C.GREEN}OK 已应用预设「{preset.get('label', name)}」"
          f"（选 s 保存生效）{C.RESET}")
    return cfg, True


def _edit_agent_params(cfg):
    """Agent 参数：直接影响每轮消耗的 token 量。"""
    a = cfg.setdefault("agent", {})
    mp = cfg.setdefault("model_params", {})
    while True:
        print()
        print(logo.divider())
        print(f"  {C.BOLD}Agent 参数{C.RESET}")
        print(logo.divider())
        print(f"    {C.CYAN}1{C.RESET}  最大步数        {C.GREEN}{a.get('max_steps')}{C.RESET}"
              f"  {C.DIM}(每轮最多几次工具调用){C.RESET}")
        print(f"    {C.CYAN}2{C.RESET}  工具输出上限    {C.GREEN}{a.get('context_tool_chars')}{C.RESET}"
              f"  {C.DIM}(越小越省 token){C.RESET}")
        print(f"    {C.CYAN}3{C.RESET}  上下文窗口      {C.GREEN}{mp.get('context_window')}{C.RESET}"
              f"  {C.DIM}(字符){C.RESET}")
        print(f"    {C.CYAN}4{C.RESET}  temperature     {C.GREEN}{mp.get('temperature')}{C.RESET}")
        print(f"    {C.CYAN}5{C.RESET}  最大输出 tokens {C.GREEN}{mp.get('max_tokens')}{C.RESET}")
        print(f"    {C.CYAN}6{C.RESET}  上下文压缩阈值  {C.GREEN}{a.get('compact_threshold')}{C.RESET}")
        print(f"    {C.CYAN}0{C.RESET}  返回")
        print(f"  {C.DIM}提示：调小「工具输出上限」和「上下文预算」是最直接的省 token 手段{C.RESET}")
        try:
            ch = input("  选择 > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return cfg, False
        if not ch or ch == "0":
            return cfg, False
        field = {
            "1": (a, "max_steps", int),
            "2": (a, "context_tool_chars", int),
            "3": (mp, "context_window", int),
            "4": (mp, "temperature", float),
            "5": (mp, "max_tokens", int),
            "6": (a, "compact_threshold", int),
        }.get(ch)
        if not field:
            continue
        d, key, cast = field
        cur = d.get(key)
        try:
            v = input(f"  新值 [{cur}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            continue
        if not v:
            continue
        try:
            d[key] = cast(v)
            print(f"  {C.GREEN}OK {key} -> {d[key]}{C.RESET}")
        except ValueError:
            print(f"  {C.RED}格式不对{C.RESET}")


def _setup_key(cfg):
    print()
    print(logo.divider())
    print(f"  {C.BOLD}配置 API Key{C.RESET}")
    print(logo.divider())
    print(f"  {C.DIM}自动识别：OpenAI / DeepSeek / Moonshot / OpenRouter /")
    print(f"  Groq / xAI / Google / Anthropic / HuggingFace{C.RESET}")
    print(f"  {C.DIM}直接粘贴 key。留空取消，输 'ollama' 用本地模型。{C.RESET}")
    print()
    try:
        raw = input(f"  {C.BOLD}Key{C.RESET} > ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return cfg, False
    if not raw:
        return cfg, False
    if raw.lower() == "ollama":
        return _setup_ollama(cfg)

    det = keys.detect(raw)
    print()
    print(f"  {C.BOLD}识别结果{C.RESET}")
    print(f"    厂商     : {C.GREEN}{det.label}{C.RESET}")
    print(f"    Base URL : {det.base_url or f'{C.RED}(需手动){C.RESET}'}")
    print(f"    Model    : {det.model or f'{C.RED}(需手动){C.RESET}'}")
    cc = {"high": C.GREEN, "medium": C.YELLOW, "low": C.RED}.get(det.confidence, "")
    print(f"    置信度   : {cc}{det.confidence}{C.RESET}")
    if det.note:
        print(f"    备注     : {C.DIM}{det.note}{C.RESET}")
    print()

    if det.confidence == "high" and det.base_url and det.model:
        try:
            ans = input("  使用该配置？(Y/n) ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return cfg, False
        if ans in ("", "y", "yes"):
            keys.apply_to_config(cfg, raw, det)
            try:
                ok = input(f"  {C.DIM}测试连接？(Y/n) {C.RESET}").strip().lower()
            except (EOFError, KeyboardInterrupt):
                ok = "n"
            if ok in ("", "y", "yes"):
                config.apply(cfg)
                from .menu import test_connection
                test_connection(dict(cfg))
            return cfg, True
        return _manual_key(cfg, raw, det)
    return _manual_key(cfg, raw, det)


def _manual_key(cfg, key, det):
    print(f"  {C.DIM}手动确认（Enter 用默认）{C.RESET}")

    def _ask(label, default):
        try:
            v = input(f"  {label} [{C.DIM}{default or '空'}{C.RESET}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            v = ""
        return v or default

    base_url = _ask("Base URL", det.base_url)
    if not base_url:
        print(f"  {C.RED}不能为空{C.RESET}")
        return cfg, False
    model = _ask("Model", det.model)
    if not model:
        print(f"  {C.RED}不能为空{C.RESET}")
        return cfg, False
    vision = _ask("Vision Model", det.vision_model or model)
    new_det = keys.DetectedKey(det.provider, det.label, base_url, model,
                                vision, "high", "")
    keys.apply_to_config(cfg, key, new_det)
    print(f"  {C.GREEN}OK 已配置{C.RESET}")
    return cfg, True


def _setup_ollama(cfg):
    print(f"  {C.DIM}Ollama 本地，无需 key{C.RESET}")
    try:
        base = input("  Base URL [http://127.0.0.1:11434/v1] > ").strip()
        model = input("  Model [llama3.2] > ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    base = base or "http://127.0.0.1:11434/v1"
    model = model or "llama3.2"
    cfg["provider"] = "ollama"
    cfg["provider_label"] = "Ollama 本地"
    o = cfg.setdefault("ollama", {})
    o["base_url"] = base
    o["model"] = model
    o["vision_model"] = model
    print(f"  {C.GREEN}OK 已配置{C.RESET}")
    return cfg, True


def _choose_provider(cfg):
    print()
    print(f"  {C.BOLD}选择厂商{C.RESET}")
    lst = keys.list_providers()
    for i, (k, label) in enumerate(lst, 1):
        print(f"    {C.CYAN}{i:>2}{C.RESET}  {label}")
    print(f"    {C.CYAN} 0{C.RESET}  返回")
    try:
        ans = input("  选择 > ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not ans.isdigit() or ans == "0":
        return cfg, False
    i = int(ans) - 1
    if not (0 <= i < len(lst)):
        return cfg, False
    pk, label = lst[i]
    p = keys.get_provider(pk)
    print(f"\n  选中：{C.GREEN}{label}{C.RESET}")
    print(f"    Base URL : {p['base_url']}")
    print(f"    Model    : {p['model']}")
    if pk == "ollama":
        try:
            ans = input("  确认？(Y/n) ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return cfg, False
        if ans not in ("", "y", "yes"):
            return cfg, False
        cfg["provider"] = "ollama"
        cfg["provider_label"] = label
        o = cfg.setdefault("ollama", {})
        o["base_url"] = p["base_url"]
        o["model"] = p["model"]
        o["vision_model"] = p["vision_model"]
        return cfg, True
    try:
        key = input(f"  粘贴 {label} 的 API Key > ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not key:
        return cfg, False
    det = keys.DetectedKey(pk, label, p["base_url"], p["model"],
                            p.get("vision_model", p["model"]), "high",
                            p.get("note", ""))
    keys.apply_to_config(cfg, key, det)
    print(f"  {C.GREEN}OK 已配置 {label}{C.RESET}")
    return cfg, True


def _edit_model(cfg):
    provider = cfg.get("provider", "openai")
    section = "ollama" if provider == "ollama" else "openai"
    s = cfg.setdefault(section, {})
    cur = s.get("model", "")
    try:
        v = input(f"  Model [{cur or '空'}] > ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not v or v == cur:
        return cfg, False
    s["model"] = v
    print(f"  {C.GREEN}OK 已改为 {v}{C.RESET}")
    return cfg, True


def _edit_base_url(cfg):
    provider = cfg.get("provider", "openai")
    section = "ollama" if provider == "ollama" else "openai"
    s = cfg.setdefault(section, {})
    cur = s.get("base_url", "")
    try:
        v = input(f"  Base URL [{cur or '空'}] > ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not v or v == cur:
        return cfg, False
    s["base_url"] = v
    print(f"  {C.GREEN}OK 已改为 {v}{C.RESET}")
    return cfg, True


def _edit_budget(cfg):
    b = cfg.setdefault("budget", {})
    print(f"  当前每日预算：{C.YELLOW}${b.get('daily_usd', 1.0)}{C.RESET}")
    try:
        v = input("  新预算（美元，0=不限）> ").strip()
    except (EOFError, KeyboardInterrupt):
        return cfg, False
    if not v:
        return cfg, False
    try:
        b["daily_usd"] = float(v)
        print(f"  {C.GREEN}OK 已改为 ${b['daily_usd']}{C.RESET}")
        return cfg, True
    except ValueError:
        print(f"  {C.RED}不是数字{C.RESET}")
        return cfg, False


def _edit_logo():
    from . import logo as lm
    print()
    print(f"  {C.BOLD}选择 Logo 风格{C.RESET}")
    names = lm.list_logos()
    for i, n in enumerate(names, 1):
        mark = f"{C.GREEN}*{C.RESET}" if n == lm.get_preferred() else " "
        print(f"    {mark} {C.CYAN}{i}{C.RESET}  {n}")
    print(f"    {C.CYAN}p{C.RESET}  全部预览")
    print(f"    {C.CYAN}0{C.RESET}  返回")
    try:
        ans = input("  选择 > ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return
    if ans == "p":
        lm.preview_all()
        try:
            input(f"  {C.DIM}回车继续{C.RESET}")
        except (EOFError, KeyboardInterrupt):
            pass
        return
    if not ans.isdigit() or ans == "0":
        return
    i = int(ans) - 1
    if not (0 <= i < len(names)):
        return
    if lm.set_preferred(names[i]):
        print(f"  {C.GREEN}OK Logo -> {names[i]}{C.RESET}")


def _cur_model(cfg):
    provider = cfg.get("provider", "openai")
    section = "ollama" if provider == "ollama" else "openai"
    raw = cfg.get(section, {}).get("model", "?")
    # [2026-09-29 fix] 设置页显示正式名，写回配置的仍是 id
    return config.model_label(raw)


# ══════════════════════════════════════════════
#  全部设置：覆盖 config.toml 里所有可配置项
#  [2026-10-03] 原菜单只露了 13 项，agent / model_params / ui /
#  permission / auto_approve / events / resume / budget / notify /
#  perception / vault / mcp 这些段大部分没有入口。这里全部摆出来，
#  逐项可改。全部本地完成，零 token。
# ══════════════════════════════════════════════

# 每项：(section, key, 标签, 类型, 可选值, 说明)
#   section 为 "" 表示顶层键
#   类型：bool / int / float / str / secret / choice / list
_ALL_SETTINGS = [
    ("连接与模型（协议·Base URL·API Key·视觉）", [
        # [2026-10-04 修] provider 存的是「接口协议」不是厂商：所有 OpenAI
        # 兼容厂商（DeepSeek/小米/智谱/月之暗面…）这里都是 openai。
        ("", "provider", "接口协议", "choice", ["openai", "ollama"],
         "openai=兼容接口（多数厂商都走它）, ollama=本地"),
        ("", "provider_label", "厂商显示名", "str", None,
         "菜单里显示的品牌名，如 DeepSeek 官方"),
        ("openai", "model", "模型名", "str", None, "主对话模型"),
        ("openai", "vision_model", "视觉模型", "str", None, "看图用"),
        ("openai", "base_url", "Base URL", "str", None, "接口地址"),
        ("openai", "api_key", "API Key", "secret", None, "留空不改"),
        ("ollama", "model", "Ollama 模型", "str", None, "本地模型名"),
        ("ollama", "base_url", "Ollama 地址", "str", None, "本地服务 URL"),
        ("ollama", "vision_model", "Ollama 视觉", "str", None, "本地视觉模型"),
    ]),
    ("模型参数（温度·Top P·最大输出·超时·重试）", [
        ("model_params", "temperature", "温度", "float", None, "越低越稳定"),
        ("model_params", "top_p", "Top P", "float", None, "采样范围，留空=默认"),
        ("model_params", "max_tokens", "最大输出", "int", None, "单次回复 token 上限"),
        ("model_params", "max_context_chars", "上下文字符上限", "int", None, "历史+工具输出总预算"),
        ("model_params", "context_window", "上下文窗口", "int", None, "模型上下文长度"),
        ("model_params", "tool_timeout", "工具超时", "int", None, "秒"),
        ("model_params", "llm_timeout", "模型超时", "int", None, "秒"),
        ("model_params", "retry_times", "重试次数", "int", None, "失败重试"),
        # [2026-10-16 新增] 单次退避上限：夹住 2**attempt 与服务端的 Retry-After。
        # 服务端要求超过它、且有备用 provider 时直接换过去（见 llm/client._wait_plan）。
        # 暴露到界面是刻意的：preset_audit_test 要求 DEFAULTS 里的键要么可调、
        # 要么进"已知不暴露"清单 —— 这个键用户真会想调（限流严格的服务商）。
        ("model_params", "retry_after_cap", "退避上限", "int", None, "秒（含 Retry-After 夹取）"),
        ("model_params", "effort", "思考档位", "choice", ["", "low", "medium", "high", "max"], "空=默认"),
    ]),
    # [2026-10-26 用户要求「把版本迭代里没进设置的功能分类补进来」]
    # 计划/Goal 本来是一条独立链路（Plan 模式 → 计划批准 → Goal 目标引擎 →
    # 远程步骤），但键散在「模型参数」和「Agent 行为」里，界面上看不出这是一
    # 类功能。这里整体成组，**只搬不新增键**（避免"死开关"）。
    ("计划与目标（计划阈值·目标步数·预算·超时）", [
        ("model_params", "plan_threshold", "计划阈值", "int", None,
         "几步以上先出计划再执行（Plan 模式同源）"),
        ("agent", "goal_max_steps", "目标步数上限", "int", None,
         "Goal 模式最多几步；0=沿用最大步数"),
        ("agent", "goal_max_tokens", "目标 token 预算", "int", None,
         "整个目标累计消耗上限"),
        ("agent", "goal_max_seconds", "目标时长上限", "int", None, "秒"),
        ("agent", "goal_max_consec_fails", "目标连败上限", "int", None,
         "连续失败几次就停"),
        ("agent", "goal_remote_steps", "目标远程步骤上限", "int", None,
         "0=关；>0=可派编队对端执行部分步骤"),
    ]),
    # [2026-10-26 方案 B] 任务链/断点是 /task、/save-task、/load-task 三个命令
    # 背后的配置，原来散在「上下文与记忆」里，看不出它是一类功能。单列一组。
    # 仍然**只搬现有键，不新增**（避免造出"拨了没反应"的死开关）。
    ("任务与断点（任务链·自动断点·保留）", [
        ("task", "enabled", "任务断点", "bool", None,
         "save-task / load-task / list-task 可用"),
        ("task", "autosave_steps", "自动断点步数", "int", None,
         "每 N 步自动落一次断点，0=只在手动/中断时落"),
        ("task", "keep", "断点保留数", "int", None, "超出按时间淘汰最旧"),
    ]),
    ("Agent 行为（步数·压缩·护栏·架构·分布式）", [
        ("agent", "max_steps", "最大步数", "int", None, "每轮最多几次工具调用"),
        # [2026-11-10 补入口] 这三个键早已登记进 DEFAULTS，但设置界面一直没有
        # 入口（preset_audit 判为「死开关」）。界面入口与配置项一一对应。
        ("agent", "max_tool_calls_per_turn", "单轮工具调用上限", "int", None,
         "单轮最多工具调用次数，默认 300"),
        ("agent", "goal_max_tool_calls", "目标工具调用上限", "int", None,
         "单个目标累计工具调用上限，默认 500"),
        ("agent", "dag_max_total_retries", "DAG 总重试上限", "int", None,
         "子任务 DAG 全链路总重试次数，默认 20"),
        # [2026-10-16 用户决定·砍掉治理] 原来这里有两项「上下文去重 / 压缩级别」，
        # 随治理一起删除：压缩现在只有一条策略，没有级别、没有去重开关可配。
        ("step_scaling", "desktop", "桌面缩放", "float", None, "桌面端步数倍数"),
        ("step_scaling", "termux", "手机缩放", "float", None, "手机端步数倍数，1.0=不打折"),
        ("agent", "step_guard", "步骤护栏", "int", None, "防跑飞"),
        # [2026-10-05 修文案] 原来写「多少轮后压上下文」，与实现不符：
        #   · 比的是 len(history) —— **消息条数**，不是轮数
        #     （一轮带工具调用会加 ~2 条/步，标称 60 实际约 30 步就触发）
        # [2026-10-16 改] 治理已砍：只有一条压缩策略，没有级别可配。
        ("agent", "compact_threshold", "压缩阈值", "int", None,
         "历史消息条数超它做一次压缩；超 2 倍必定压；占用 ≥75% 连模型摘要一起走"),
        ("agent", "keep_recent", "保留最近", "int", None, "压缩时留几条"),
        # [2026-10-16 补登记·审计发现] 这三个旋钮此前**代码在用、定义点没有**，
        # 于是永远是兜底值、在界面上也点不出来（详见 config.py 同名常量注释）。
        ("agent", "history_tool_chars", "工具结果入历史上限", "int", None,
         "超过就折成头+尾并留「完整输出」路径；0 = 不限制"),
        ("agent", "rotate_threshold", "换新对话阈值", "float", None,
         "占用到这个比例建议开新对话（带交接摘要），0.5~0.99"),
        ("model_params", "vision_temperature", "视觉温度", "float", None,
         "留空/None = 跟主温度走"),
        ("agent", "context_tool_chars", "工具输出上限", "int", None, "越小越省 token"),
        # [2026-10-16 补登记·效率审计发现] 工具 schema 按需加载四件套。
        # 此前**代码在用（config.py 定义 + apply() 从 agent 段读）、DEFAULTS 没登记、
        # 界面也没有** → 想开只能手改 config.toml；而实测开了能省大半 schema 字符
        # （docs/token_economy_research.md：省 67%）。默认仍为关（与改动前逐字节一致）。
        ("agent", "tool_schema_lean", "工具按需加载", "bool", None,
         "只发「核心 ∪ 已解锁 ∪ 与本轮任务相关」的工具 schema，省 token"),
        ("agent", "tool_schema_lean_max", "按需加载上限", "int", None,
         "精简后工具数上限，0=不限（超限就不精简）"),
        ("agent", "tool_schema_lean_extra", "按需加载常驻", "str", None,
         "额外常驻的工具名，逗号分隔"),
        ("agent", "tool_schema_lean_keep_unlocked", "按需加载保底", "bool", None,
         "True = 预设基线解锁的工具也照发（更保守）"),
        ("agent", "reasoning_max_chars", "思考字数上限", "int", None, None),
        ("agent", "dup_limit", "重复上限", "int", None, "同义反复几次收手"),
        ("agent", "self_doubt_step_limit", "自检步数限", "int", None, None),
        ("agent", "self_doubt_think_chars", "自检字数限", "int", None, None),
        ("agent", "autopilot_max_steps", "自动驾步数", "int", None, None),
        ("agent", "autopilot_attempts", "自动驾尝试", "int", None, None),
        ("agent", "digest_budget", "摘要预算", "int", None, None),
        ("agent", "tool_head", "工具头部保留", "int", None, None),
        ("agent", "tool_tail", "工具尾部保留", "int", None, None),
        ("agent", "parallel_max_tasks", "并行任务数", "int", None, None),
        ("agent", "per_entry_cap", "单条上限", "int", None, None),
        # [2026-10-26] 5 个 goal_* 键已整体搬到「计划与目标」组（只搬不删）。
        ("agent", "shell_timeout", "Shell 超时", "int", None, "秒"),
        # [2026-10-16 新增·§72] 命令方言路由：Windows 上把 PowerShell 与
        # POSIX（Git Bash）两种方言自动接上，省掉「写错方言 -> 白跑一回合」。
        ("agent", "shell_dialect", "命令方言路由", "bool", None,
         "cmdlet/$env: 走 PowerShell、POSIX 命令走 Git Bash；认不出照旧走 cmd"),
        ("agent", "confirm_shell", "Shell 需确认", "bool", None, "执行命令前问一下"),
        ("agent", "wakelock", "保持唤醒", "bool", None, "防息屏中断"),
        ("agent", "subagent_max_steps", "子Agent步数", "int", None, None),
        ("agent", "max_workers", "并发工作数", "int", None, None),
        ("agent", "subagent_timeout", "子Agent超时", "int", None, "秒"),
        # [2026-10-17 新增·v2 M4 分布式编排] union 的 ASSIGN 与 fleet 架构的旋钮。
        # 默认全关/空 —— 不开时 union/fleet 的行为与升级前逐字节一致；
        # 远端花的是对端自己的 key，本地只记 usage.remote（设计稿 §5.4.3）。
        ("agent", "arch_union_distribute", "union 分布式派活", "int", None,
         "1=切出的 lane 可按编队清单派给别的设备；0=全在本机（默认）"),
        ("agent", "arch_union_strict", "union 回退即失败", "int", None,
         "1=对端不可达时不回退本机、整单失败；0=回退并如实标注"),
        ("agent", "arch_fleet_peers", "fleet 编队清单", "str", None,
         "逗号分隔的设备名（名册里要有）；空=fleet 架构不可用"),
        ("agent", "arch_fleet_timeout", "fleet 每台等待（秒）", "int", None,
         "fleet 发一份简报给每台设备等回信的秒数"),
        ("agent", "arch_fleet_min_responses", "fleet 最少回应数", "int", None,
         "有效回应不足这个数就如实降级为本机单跑"),
    ]),
    ("界面与显示（主题·时间戳·分页·彩色·侧栏·光标）", [
        # [2026-10-28 空壳清理] 删掉 ui.pager / ui.pager_lines / ui.color：
        # 分页实际读 STATE["pager"/"pager_lines"]（/pager 命令控制，state.py:31），
        # 颜色实际读 ui.color_mode（config.py:1486 / ui_spec.py:367），
        # 这三个键写进配置没有任何行为消费者，属于「拨了没反应」的空壳项。
        # [2026-10-04 补] 此项原先不在面板里，但它是「工具输出要不要截断」的总开关
        ("ui", "full_tool_output", "工具输出完整", "bool", None, "True=不截断不折叠"),
        ("ui", "wrap_width", "换行宽度", "int", None,
         "0=按终端宽度自动（改后需重启生效）"),
        # [2026-10-22] TUI 设置中心新增/补登记：三个界面共用这一份设置 schema，
        # 否则 config 里能写、`xlly setup` 却看不到（preset_audit 会抓漂移）。
        ("ui", "auto_resume_session", "启动自动接续会话", "bool", None,
         "开=启动时跳到最近有内容的对话；关=只打开当前会话"),
        ("ui", "resume_history", "接续时回放历史", "bool", None,
         "开=自动接续后显示该会话旧消息；关=只接上下文不回放"),
        ("ui", "sidebar", "启动侧栏", "bool", None, "开=默认展开计划/任务侧栏"),
        ("ui", "sidebar_auto_wide", "侧栏大屏自动展开", "bool", None,
         "开=大屏自动展开侧栏"),
        ("ui", "sidebar_auto_min_cols", "侧栏自动展开阈值", "int", None,
         "≥ 该列宽才自动展开侧栏"),
        ("ui", "settings_split", "设置中心左右分栏", "bool", None,
         "开=设置根视图左栏分类常驻、右栏显示该分类条目（宽屏≥100列生效）"),
        ("ui", "show_ts", "显示时间戳", "bool", None, None),
        ("ui", "show_thinking", "展开思考块", "bool", None, None),
        ("ui", "show_tool_detail", "展开工具详情", "bool", None, None),
        # [2026-11-15 修·工具输出过长] 折叠阈值（TUI 侧条目走 i18n key，见
        # tui_settings._slash_items_ui；这里保证 CLI 设置面板同样有入口）
        ("ui", "tool_preview_lines", "工具输出折叠行数", "int", None,
         "折叠态最多显示几行；超出只显示「共 M 行」并提示 Ctrl+O 展开"),
        ("ui", "tool_preview_lines_cmd", "命令输出折叠行数", "int", None,
         "shell/命令类工具的折叠行数（默认 10）"),
        ("ui", "mouse", "鼠标支持", "bool", None, "滚轮/点击/拖选"),
        ("ui", "bell", "完成响铃", "bool", None, None),
        ("ui", "notify", "桌面通知", "bool", None, "OSC 9"),
        ("ui", "scroll_speed", "滚动速度", "int", None, "滚轮每格行数"),
        ("ui", "scroll_accel", "滚动加速", "bool", None, None),
        ("ui", "leader_timeout", "leader 等待秒数", "float", None,
         "Ctrl+X 之后等第二键的时间"),
        ("ui", "cursor_style", "光标样式", "choice",
         ["block", "underline", "bar"], None),
        ("ui", "cursor_blink", "光标闪烁", "bool", None, None),
        ("ui", "theme", "主题", "choice", ["dark", "light"], None),
        ("ui", "statusline", "自定义状态行", "str", None, "空=默认"),
        ("ui", "vim_mode", "Vim 模式", "bool", None, None),
    ]),
    # [2026-10-11 新增] agent's lang：跨设备 agent 互联（"agents 组"）
    # 名册的增删改用 `/agents add|rm`（或 data/agents_lang.json）；这里放那几个全局开关，
    # 免得为了改名字/口令还得手改 config.toml。
    ("agentlang 跨设备互联", [
        ("agents", "enabled", "总开关", "bool", None, "关=不收也不发"),
        ("agents", "role", "本机角色", "choice", ["master", "worker"],
         "master=主（名册里加设备就能用）｜worker=从（不用配，主连着就能用）"),
        ("agents", "self_name", "本机名字", "str", None, "群里怎么称呼这台（空=平台名）"),
        ("agents", "token", "群口令", "secret", None, "两端必须一致；也可用环境变量"),
        ("agents", "peers", "agents 组（名册）", "str", None,
         "写法：phone@192.168.1.7:8765, usb@1.2.3.4:8765（也可用 /agents add）"),
        ("agents", "accept_master", "接受未登记的主", "bool", None,
         "从机默认开：不然主还得被从加一遍名册，就不是『加了就能用』"),
        ("agents", "auto_learn", "自动记下找过我的设备", "bool", None, None),
        ("agents", "pull", "连不上就排队等它来取", "bool", None,
         "主没有对方可达路径时用（穿透 NAT）"),
        ("agents", "timeout", "等回信秒数", "int", None, None),
        ("agents", "task_max_seconds", "接受委托的等待", "int", None, "超时先回『已接手』"),
        ("agents", "allow_tasks", "允许别人委托我干活", "bool", None, "关=只能我不理它"),
        ("agents", "port", "本机 agent 端口", "int", None, "判回环地址算不算我自己"),
        # [2026-10-17 v2 M1] 可靠投递旋钮（设计稿 §7：三处同登记；默认关不变）
        ("agents", "max_skew", "防重放时间窗（秒）", "int", None,
         "签名时间超出这个窗就拒收；0=回到旧行为（唯一默认开的 v2 项）"),
        ("agents", "rate_limit_per_min", "每设备每分钟限流", "int", None, "0=不限（旧行为）"),
        ("agents", "audit", "审计日志", "bool", None, "关=不产生新文件（data/agents_lang-audit.log）"),
        ("agents", "lease_seconds", "排队任务租约（秒）", "int", None, "只影响「连不上就排队」模式"),
        ("agents", "max_attempts", "排队任务最多重投", "int", None, "超了标失败，写明重投过几次"),
        ("agents", "done_keep", "幂等存档保留条数", "int", None, "防重复执行；重启后仍管用"),
        ("agents", "cancel_poll_interval", "拉取模式查取消间隔（秒）", "int", None, "长任务期间问主「取消了没」"),
        # [2026-10-17 v2 M2] 能力清单与路由（设计稿 §7：三处同登记；默认=旧行为）
        ("agents", "caps_tags", "本机工具标签", "str", None,
         "逗号分隔；路由按标签派活（如「有摄像头,大屏」），空=只按平台名"),
        ("agents", "fleet_timeout", "现场取能力的等待（秒）", "int", None,
         "只影响 /agents caps 与 peer_caps 工具；平时走缓存"),
        # [2026-10-17 v2 M5] 协作状态与续用（设计稿 §7：三处同登记）
        ("agents", "accept_handoff", "接受会话接力包", "bool", None,
         "关=别的设备发来的接力包直接拒（只影响新 kind=handoff）"),
        ("agents", "handoff_keep", "接力包保留份数", "int", None, "每台设备留几份"),
        ("agents", "sync_lessons", "记忆增量交换", "bool", None,
         "默认关；开=允许与对端换经验（lessons_digest/lessons_fetch）"),
        # [2026-10-17 v2 M6] 发现与延迟（设计稿 §7：三处同登记；默认=旧行为）
        ("agents", "discovery", "UDP 信标发现", "choice", ["off", "broadcast"],
         "off=不起监听不发信标；broadcast=同网段自动发现（Windows 首次会弹防火墙）"),
        ("agents", "discovery_port", "发现端口", "int", None, "信标 UDP 端口（默认 8766）"),
        ("agents", "discovery_interval", "信标周期（秒）", "int", None, None),
        ("agents", "discovery_ttl", "发现条目过期（秒）", "int", None,
         "过期只清理自动发现的条目；手填/config 永不碰"),
        ("agents", "max_wait", "取活等待上限（秒）", "int", None,
         "pull 长轮询：有活即回、超时回空；0=旧行为（立即返回）"),
    ]),
    # [2026-10-26 修·误伤] HTTP 滑动窗口限流的开关。0.41.2 只豁免了「服务端自己的
    # IP」，没豁免「连过来的手机/局域网设备」，导致手机跑 agent 时 UI 轮询+SSE
    # 打满 300/min 共享桶 → 429「请求过于频繁」→ 断开。现在受信来源扩到
    # 同局域网设备 + allow_cidrs，并补上这三个设置入口（此前 TUI 里根本找不到）。
    ("服务端（HTTP·限流·信任网段）", [
        ("server", "rate_limit_localhost", "本机/局域网也限流（严格）", "bool", None,
         "关（默认）= 本机回环 + 同一 WiFi/局域网的手机等受信设备不限流；开 = 连本机也按上限限流（安全加固/测试用，日常别开，开了活跃会话会被自家轮询掐断）"),
        ("server", "rate_per_min", "每分钟请求上限", "int", None,
         "每 IP 每分钟请求数；默认 300。调大可避免活跃会话被自家 UI 轮询误伤（改后需重启后端才生效）"),
        ("server", "rate_limit_allow_cidrs", "额外信任网段", "str", None,
         "逗号分隔的 CIDR，如 192.168.1.0/24；这些网段视为受信、不限流（改后需重启后端才生效）"),
    ]),
    ("权限与安全（级别·自动审批·保护）", [
        ("permission", "level", "权限档位", "choice", ["manual", "auto", "full"], "手动/自动/全放"),
        ("permission", "confirm_timeout", "确认等待", "int", None, "秒"),
        ("permission.auto", "enabled", "自动批准", "bool", None, "总开关"),
        ("permission.auto", "default", "未命中兜底", "choice", ["allow", "ask"], None),
        ("permission.auto", "max_risk", "自动批上限", "choice",
         ["low", "medium", "high", "critical"], "风险不超过它才自动批"),
        ("permission.auto", "dev", "开发方向也自动批", "bool", None, "改自身代码"),
        ("permission.auto", "audit", "写审计日志", "bool", None, None),
        ("permission.auto", "protect", "保护敏感路径", "bool", None, "secrets/系统区"),
        ("permission.auto", "deny_tools", "永远要问的工具", "list", None, "逗号分隔"),
        ("permission.auto", "allow_tools", "永远自动批的工具", "list", None, "逗号分隔"),
    ]),
    ("事件与通知（事件系统·轮询·保留）", [
        ("events", "enabled", "事件系统", "bool", None, None),
        ("events", "poll_interval", "轮询间隔", "int", None, "秒"),
        ("events", "keep_days", "保留天数", "int", None, None),
        # [2026-10-26] 4 个「死键」中有 3 个已接线（原 2026-10-05 因零消费者摘掉）：
        #   notify.on_done            回合正常完成时是否提醒（tui_loop._ring(done=True)）
        #   perception.auto_copy_code 验证码是否自动复制（perception/notify_watch）
        #   perception.auto_vibrate   验证码是否震动（同上）
        # vault.auto_prompt 在「MCP 外部工具」组下方（见该组）。
        ("notify", "on_done", "完成时提醒", "bool", None, "回合正常结束时发通知/响铃"),
    ]),
    ("恢复与续接（自动续接·重连·卡死判定）", [
        ("resume", "auto", "自动续接", "bool", None, "重启后接回中断任务"),
        ("resume", "max_attempts", "最多续接次数", "int", None, "防死循环"),
        ("resume", "stale_seconds", "卡死判定", "int", None, "心跳停多久算卡死"),
        ("resume", "interactive", "续接轮等回答", "bool", None, None),
        ("resume", "notify", "续接时通知", "bool", None, None),
        ("resume", "reconnect_timeout", "重连等待上限", "int", None, "秒"),
        ("resume", "reconnect_interval", "重连轮询间隔", "int", None, "秒"),
    ]),
    ("预算与感知（每日预算·环境感知·通知）", [
        ("budget", "daily_usd", "每日预算", "float", None, "美元，0=不限"),
        ("budget", "warn_at", "预警比例", "float", None, "0-1"),
        ("perception", "enabled", "环境感知", "bool", None, None),
        ("perception", "notify_watch", "感知通知", "bool", None, None),
        # [2026-10-26] 已接线（见 perception/notify_watch._handle_one 读 _perception_cfg）
        ("perception", "auto_copy_code", "验证码自动复制", "bool", None,
         "收到验证码时复制到剪贴板"),
        ("perception", "auto_vibrate", "验证码震动", "bool", None,
         "收到验证码时震动提醒（Termux）"),
    ]),
    # [2026-10-26 方案 B] vault.enabled 已搬到「记忆与经验」组（记忆库属于记忆
    # 链路，不属于 MCP）。这里只剩 MCP 自身，组名随之收窄。
    ("MCP 外部工具（开关·服务配置）", [
        # [2026-10-26] auto_prompt 已接线：server/app.py 启动提示受它控制。
        ("vault", "auto_prompt", "启动提示解锁", "bool", None,
         "保险库已启用但未解锁时，启动时提示"),
        ("mcp", "enabled", "MCP", "bool", None, "外部工具协议"),
        ("mcp", "servers", "MCP 服务", "str", None, "JSON 数组配置"),
    ]),
    ("热加载与工具（热加载·工具档位·锁回）", [
        ("hotload", "enabled", "热加载", "bool", None, "每轮自动吃进新插件/新配置"),
        ("hotload", "cooldown", "冷却", "float", None, "秒"),
        ("hotload", "auto_unlock", "自动解锁工具", "bool", None, None),
        ("hotload", "watch_config", "监视配置", "bool", None, None),
        ("hotload", "max_per_tick", "每轮上限", "int", None, None),
        ("tools", "tier", "工具档位", "choice",
         ["low", "mid", "high", "xhigh", "ultra", "max"], "决定解锁多少工具"),
        # [2026-10-05 接通] lock_after_turn 原来是死键（界面有开关、代码不读），
        # 已在 agent/loop.py 接上：False=保留上一轮临时解锁的工具。
        ("tools", "lock_after_turn", "回合后锁回", "bool", None,
         "关=保留上轮临时解锁的工具"),
        # [2026-11-10 接线] `agent/tool_scheduler.py` 一直读
        # `config.TOOL_PARALLELISM`，但 config 从未提供 → 用户改不了。
        ("tools", "parallelism", "工具并发度", "int", None,
         "1-32；默认 8，超过上限按 32 夹取"),
    ]),
    # ⚠️ [2026-10-05 更正] 这里一度新增过一个「模型参数（高级）」组，是**多余的**：
    # 上面早就有「模型参数」组，10 个 model_params 键**本来就全部暴露**。
    # 我当时的审计脚本只扫了写死的几个段名，漏掉 model_params，于是误判成
    # "完全没暴露"。已撤销新增，避免界面出现两组同名参数。
    # ── [0.28 新增] 本轮迭代的开关。全部登记在 DEFAULTS 里，这里给出界面入口，
    # 满足「所有新增模块可开关」；也能让 preset_audit_test 的
    # 「DEFAULTS ↔ 设置界面 schema 一致」继续成立。
    ("上下文与摘要（自动摘要·冷却·钉结论）", [
        ("context", "auto_summarize", "超阈值自动摘要", "bool", None,
         "默认关。开启后超限时调模型摘要历史，而不是直接丢弃对话"),
        ("context", "summary_ratio", "摘要触发比例", "float", None,
         "占用超过该比例才考虑摘要（0.5~0.99）"),
        ("context", "summary_cooldown", "摘要冷却", "float", None,
         "两次自动摘要的最小间隔（秒），防抖防烧钱"),
        ("context", "pin_max", "关键结论上限", "int", None,
         "最多钉住多少条任务结论（压缩时永不丢弃）"),
        # [2026-11-10 接线] `tools/output_trim.py` 一直读
        # `config.CONTEXT_TRIM_BYTES`，但 config 从未提供 → 用户改不了。
        ("context", "trim_bytes", "输出裁剪阈值", "int", None,
         "字节；工具输出超过才裁剪，默认 8192"),
        # [2026-10-26 方案 B] 3 个 task.* 键已整体搬到「任务与断点」组（只搬不删）。
    ]),
    # [2026-10-26 方案 B] 记忆/经验/记忆库/嵌入原本挤在「日志与写保护」里，
    # 和日志、diff 混在一起看不出是一条链路（写经验 → 召回往事 → 钉结论）。
    # 单列一组；同样只搬现有键。
    ("记忆与经验（情节记忆·经验沉淀·记忆库·嵌入）", [
        ("memory", "episodic_inject", "注入相关往事", "bool", None,
         "按本轮输入召回情节记忆（原先只写不读）"),
        ("memory", "episodic_inject_top", "往事注入条数", "int", None,
         "1-5，宁少勿多，避免占上下文"),
        ("memory", "longterm_enabled", "长记忆按相关度注入", "bool", None,
         "只发命中的几条，不再每次全量发送；关掉则回退旧的全量注入"),
        ("memory", "longterm_top", "长记忆条数", "int", None,
         "每轮最多注入几条（1-20，默认 5）"),
        ("memory", "longterm_budget", "长记忆字符上限", "int", None,
         "注入文本硬上限（120-4000，默认 600）"),
        ("memory", "longterm_half_life_days", "长记忆半衰期", "int", None,
         "越久远的记忆越不占优（天，默认 30）"),
        ("learning", "sink", "失败自动沉淀经验", "bool", None,
         "判据已改为读 trace 里的真实成败（原先靠前缀猜，会写编造教训）；"
         "改后需重启（模块导入时快照，环境变量 XLLY_LEARNING_SINK 优先）"),
        ("learning", "feedback", "经验权重按成败调", "bool", None,
         "命中过的经验按有用/没用调权重，技能草稿可转正；改后需重启"),
        ("vault", "enabled", "记忆库", "bool", None,
         "加密记忆库；解锁后可被记忆工具读写"),
        ("embed", "local_only", "嵌入仅本地", "bool", None,
         "禁止把文本发给远端 embedding 接口"),
    ]),
    ("代码检索与批量（CKG·批量脚本·插件）", [
        ("ckg", "enabled", "CKG 本地代码索引", "bool", None,
         "项目代码向量检索；纯本地，源码不外传"),
        ("ckg", "auto_inject", "CKG 自动注入", "bool", None,
         "把检索命中的片段自动注入上下文"),
        ("ckg", "top_k", "CKG 召回条数", "int", None, None),
        ("ckg", "max_chars", "CKG 注入上限", "int", None, "字符数"),
        ("ckg", "dir", "CKG 默认目录", "str", None, "相对当前工作目录"),
        ("batch", "enabled", "批量任务脚本", "bool", None, ".task 顺序执行模式"),
        ("batch", "max_steps", "批量步数上限", "int", None, "单个 .task 最多几步"),
        # [2026-10-28 空壳清理] 删掉 plugin.state_enabled：插件启停的真实机制是
        # 文件态（.py ↔ .bak，见 plugin_state.py），plugins.json 只记账；
        # config.PLUGIN_STATE_ENABLED 全包 0 引用，拨了不会有任何效果。
    ]),
    # [2026-10-26 方案 B] 原「日志与写保护」一个组里塞了日志/写保护/记忆/经验/
    # 嵌入五件事，用户找不到。这里拆成两族：日志归日志，写保护与高危确认归安全。
    # 只搬现有键，键的集合与拆分前完全一致。
    ("日志与审计（级别·思考·工具·回合·保留）", [
        ("log", "level", "日志级别", "choice",
         ["DEBUG", "INFO", "WARN", "ERROR"], "原来只能改环境变量"),
        ("log", "persist_thoughts", "记录思考正文", "bool", None,
         "默认关：体积与隐私"),
        ("log", "persist_tools", "记录工具调用", "bool", None,
         "工具名/耗时/参数（已脱敏）"),
        ("log", "turn_file", "写回合日志", "bool", None,
         "data/logs/turns-YYYYMMDD.jsonl"),
        ("log", "keep_days", "日志保留天数", "int", None, None),
    ]),
    ("写保护与安全（diff·防误覆盖·备份·高危确认）", [
        ("files", "diff_preview", "写前 diff 预览", "bool", None,
         "有确认通道时才生效，无人值守不阻塞"),
        ("files", "freshness_guard", "防误覆盖源码", "bool", None,
         "读过之后文件被改动过就拒绝写"),
        ("files", "backup", "工作区外留备份", "bool", None, "写前生成 .bak"),
        ("safety", "force_ask", "高危强制询问", "bool", None,
         "批量删除/改系统配置/内网穿透/网络扫描"),
        ("safety", "double_confirm", "二次确认", "bool", None,
         "两类高危需连续两道 Y/N"),
    ]),
]

_BOOL_TRUE = ("1", "y", "yes", "true", "on", "开", "是")
_BOOL_FALSE = ("0", "n", "no", "false", "off", "关", "否")


def _read_val(cfg, sec, key):
    """sec 支持点号多层路径，如 permission.auto。"""
    d = cfg
    if sec:
        for part in sec.split("."):
            d = d.get(part) if isinstance(d, dict) else None
            if d is None:
                return None
    return d.get(key) if isinstance(d, dict) else None


def _assign_val(cfg, sec, key, new):
    """按点号路径写值，中间层不存在就补出来。"""
    d = cfg
    if sec:
        for part in sec.split("."):
            nxt = d.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                d[part] = nxt
            d = nxt
    d[key] = new


def _dump_cfg(cfg):
    from .. import config_loader as _cl
    try:
        safe = _cl.redact(dict(cfg))
    except Exception:
        safe = cfg
    print()
    print(logo.divider())
    print(f"  {C.BOLD}当前完整配置（敏感字段已脱敏）{C.RESET}")
    print(logo.divider())
    for sec in sorted(safe.keys()):
        v = safe[sec]
        if isinstance(v, dict):
            print(f"  {C.CYAN}[{sec}]{C.RESET}")
            for k in sorted(v.keys()):
                print(f"    {k} = {v[k]}")
        else:
            print(f"  {C.CYAN}{sec}{C.RESET} = {v}")
    print()


def _edit_one(cfg, sec, key, label, kind, choices):
    cur = _read_val(cfg, sec, key)
    show = "(未设置)"
    if cur not in (None, ""):
        show = _mask(str(cur)) if kind == "secret" else str(cur)
    hint = f" ({'/'.join(choices)})" if (kind == "choice" and choices) else ""
    try:
        raw = input(f"  {label} [{show}]{hint} > ").strip()
    except (EOFError, KeyboardInterrupt):
        return False
    if not raw:
        return False
    if kind == "bool":
        lv = raw.lower()
        if lv in _BOOL_TRUE:
            new = True
        elif lv in _BOOL_FALSE:
            new = False
        else:
            print("  [!!] 请输入 y / n")
            return False
    elif kind == "int":
        try:
            new = int(raw)
        except ValueError:
            print("  [!!] 需要整数")
            return False
    elif kind == "float":
        try:
            new = float(raw)
        except ValueError:
            print("  [!!] 需要数字")
            return False
    elif kind == "choice":
        if choices and raw not in choices:
            print(f"  [!!] 只能是 {' / '.join(choices)}")
            return False
        new = raw
    elif kind == "list":
        new = [x.strip() for x in raw.split(",") if x.strip()]
    else:
        new = raw
    _assign_val(cfg, sec, key, new)
    print(f"  {C.GREEN}OK {label} -> {new}{C.RESET}")
    return True


_GRID_ANSI = None


def _vis_len(s):
    """显示宽度：中文/全角算 2，ANSI 颜色码不计入。"""
    global _GRID_ANSI
    from . import widths as _widths      # [2026-10-04] 收敛宽度/ANSI
    return _widths.dw(s)


def _grid(rows, cols=3, gap=3, min_w=24):
    """把已带颜色的若干行按 cols 列并排打印，按显示宽度对齐。

    [2026-10-04 新增] 设置面板原来一律单列竖排，13 个入口占 13 行、
    _edit_group 里 30 个参数占 30 行，横向大片留白。终端状态栏宽度
    约是正文的两倍，横着排能少翻屏。这里按列优先（竖着读）排，
    顺序与单列时一致，不会让人找不着北。
    """
    rows = [r for r in rows if r is not None]
    if not rows:
        return
    n = len(rows)
    per = (n + cols - 1) // cols
    widths = []
    for c in range(cols):
        w = 0
        for r in range(per):
            i = c * per + r
            if i < n:
                w = max(w, _vis_len(rows[i]))
        widths.append(w)
    for r in range(per):
        line = ""
        for c in range(cols):
            i = c * per + r
            if i >= n:
                continue
            cell = rows[i]
            if c < cols - 1:
                pad = widths[c] - _vis_len(cell) + gap
                cell = cell + " " * max(1, pad)
            line += cell
        print("  " + line.rstrip())


def _persona_input(prompt):
    """读一行；Ctrl+C 返回 None。"""
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def _persona_write(ps, name, label, desc, body):
    try:
        ps.save_persona(name, label, desc, body)
        print(f"  {C.GREEN}OK 已保存人格 {label}（{name}）{C.RESET}")
        return True
    except Exception as e:
        print(f"  {C.RED}[!!] 保存失败：{e}{C.RESET}")
        return False


def _persona_new(ps):
    """新建人格：内部名 / 显示名 / 描述 / 说话风格。"""
    print()
    print(f"  {C.BOLD}新建人格{C.RESET}（内部名只能用字母数字下划线）")
    name = _persona_input("  内部名（如 xiao_jing）> ")
    if name is None or not name.strip():
        return
    name = name.strip()
    if ps.get_persona(name):
        print(f"  {C.YELLOW}已存在同名人格；改用「编辑」或换个名字{C.RESET}")
        return
    label = _persona_input("  显示名（如 小鲸）> ") or name
    desc = _persona_input("  一句话描述（可空）> ") or ""
    print(f"  {C.DIM}说话风格可多行输入，空行结束；直接回车则留空{C.RESET}")
    lines = []
    while True:
        ln = _persona_input("  | ")
        if ln is None or ln.strip() == "":
            break
        lines.append(ln)
    body = "\n".join(lines)
    if _persona_write(ps, name, label.strip(), desc.strip(), body):
        print(f"  {C.DIM}提示：在主菜单里输入编号即可切到它{C.RESET}")


def _persona_edit(ps, name):
    """编辑指定人格：显示现状，逐字段问，直接回车表示不改。"""
    p = ps.get_persona(name)
    if not p:
        print(f"  {C.RED}[!!] 找不到人格 {name}{C.RESET}")
        return
    print()
    print(f"  {C.BOLD}编辑人格 {p['label']}{C.RESET}（直接回车 = 不改）")
    print(f"  {C.DIM}当前描述：{p['desc'] or '（空）'}{C.RESET}")
    print(f"  {C.DIM}当前风格：{C.RESET}")
    for ln in (p["body"] or "").splitlines():
        print(f"    {C.DIM}{ln}{C.RESET}")
    label = _persona_input("  新显示名 > ")
    if label is None:
        return
    desc = _persona_input("  新描述 > ")
    if desc is None:
        return
    print(f"  {C.DIM}新说话风格（多行，空行结束；直接回车 = 不改）{C.RESET}")
    lines = []
    while True:
        ln = _persona_input("  | ")
        if ln is None or ln.strip() == "":
            break
        lines.append(ln)
    _persona_write(
        ps, name,
        label.strip() or p["label"],
        desc.strip() or p["desc"],
        "\n".join(lines) or p["body"],
    )


def _persona_menu(cfg):
    """人格管理：切换 / 新建 / 编辑 / 删除。

    人格不存在 config.toml 里，走 data/personas/*.md + current_persona，
    所以它是「全部设置」面板类目比对查不出来的那一块——只能单独给入口。
    """
    try:
        from ..persona import store as ps
    except Exception as e:
        print(f"  {C.RED}[!!] 人格模块不可用：{e}{C.RESET}")
        return
    while True:
        items = ps.list_personas()
        cur = ps.get_current()
        cur_label = cur
        for p in items:
            if p["name"] == cur:
                cur_label = p["label"]
        print()
        print(logo.divider("="))
        print(f"  {C.BOLD}人格{C.RESET}   当前：{C.GREEN}{cur_label}{C.RESET} "
              f"{C.DIM}({cur}) — 改动下一轮对话生效{C.RESET}")
        print(logo.divider("="))
        rows = []
        for i, p in enumerate(items, 1):
            star = "*" if p["name"] == cur else " "
            rows.append(
                f"{C.CYAN}{i:>2}{C.RESET}{star} {p['label']} "
                f"{C.DIM}{p['name']}{C.RESET}")
        _grid(rows, cols=3, gap=4, min_w=28)
        print()
        print(f"  {C.CYAN}n{C.RESET} 新建    {C.CYAN}e{C.RESET} 编辑当前    "
              f"{C.CYAN}d{C.RESET} 删除    {C.CYAN}v{C.RESET} 看完整内容    "
              f"{C.CYAN}0{C.RESET} 返回")
        ch = _persona_input("  选择 > ")
        if ch is None:
            return
        ch = ch.strip().lower()
        if not ch or ch == "0":
            return
        if ch == "n":
            _persona_new(ps)
            continue
        if ch == "e":
            _persona_edit(ps, cur)
            continue
        if ch == "v":
            p = ps.get_persona(cur)
            print()
            for ln in (p or {}).get("body", "").splitlines():
                print(f"    {ln}")
            continue
        if ch == "d":
            nm = _persona_input("  要删除的内部名 > ")
            if nm is None:
                continue
            nm = nm.strip()
            if not nm:
                continue
            if nm == cur:
                print(f"  {C.YELLOW}当前正在用的人格不能删，先切走{C.RESET}")
                continue
            if ps.delete_persona(nm):
                print(f"  {C.GREEN}OK 已删除 {nm}{C.RESET}")
            else:
                print(f"  {C.YELLOW}没有这个人格{C.RESET}")
            continue
        if ch.isdigit():
            i = int(ch)
            if 1 <= i <= len(items):
                target = items[i - 1]
                if ps.set_current(target["name"]):
                    print(f"  {C.GREEN}OK 已切到 {target['label']}"
                          f"（下一轮对话生效）{C.RESET}")
                    print(f"  {C.DIM}提示：当前这一轮仍用旧人格，属正常{C.RESET}")
            continue
        print("  [!!] 未知选项")


def _edit_group(cfg, name, items):
    dirty = False
    while True:
        print()
        print(logo.divider())
        print(f"  {C.BOLD}{name}{C.RESET}")
        print(logo.divider())
        rows = []
        for i, (sec, key, label, kind, choices, desc) in enumerate(items, 1):
            cur = _read_val(cfg, sec, key)
            if kind == "secret" and cur:
                cur = _mask(str(cur))
            shown = "(未设置)" if cur in (None, "") else str(cur)
            rows.append(f"{C.CYAN}{i:>2}{C.RESET} {label} "
                        f"{C.GREEN}{shown}{C.RESET}")
        _grid(rows, cols=2, gap=4, min_w=34)
        print()
        print(f"  {C.CYAN} 0{C.RESET}  返回")
        try:
            ch = input("  选择 > ").strip()
        except (EOFError, KeyboardInterrupt):
            return cfg, dirty
        if not ch or ch == "0":
            return cfg, dirty
        if not ch.isdigit():
            continue
        i = int(ch)
        if not (1 <= i <= len(items)):
            continue
        sec, key, label, kind, choices, _desc = items[i - 1]
        if _edit_one(cfg, sec, key, label, kind, choices):
            dirty = True


def _agents_lang_menu(cfg):
    """设置里的「agent's lang」管理页：看/加/删/停用设备 + 探活 + 测委托。

    [2026-10-11 新增] 补的是上一版的缺口：名册过去只能在 `/agents` 命令里改，
    设置面板里只有一个 `peers` 文本框 —— 用户直接问「为什么设置里面不能添加和管理」。
    这里把名册的增删改、探活、群口令、角色做成一个**设置内的子菜单**，
    与 `/agents` 命令共用同一份数据（data/agents_lang.json）。
    """
    from ..agents_lang import registry as R
    from ..agents_lang import service as S
    from ..agents_lang import transport as T
    from ..agents_lang import protocol as P

    while True:
        _agents_lang_dump(R, S, T, P)
        print()
        print(f"  {C.CYAN}a{C.RESET} 加设备（名字@IP:端口 或 只写名字）"
              f"   {C.CYAN}r{C.RESET} 删   {C.CYAN}e{C.RESET} 启用/停用")
        print(f"  {C.CYAN}p{C.RESET} 探活(hello)   {C.CYAN}t{C.RESET} 委托一件小活试试"
              f"   {C.CYAN}s{C.RESET} 改本机名字   {C.CYAN}k{C.RESET} 群口令")
        print(f"  {C.CYAN}o{C.RESET} 角色 master/worker   {C.CYAN}q{C.RESET} 返回")
        print()
        try:
            ch = input(f"  {C.BOLD}选择{C.RESET} > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if _agents_lang_action(ch, cfg, R, T) == "return":
            return


def _agents_lang_dump(R, S, T, P) -> None:
    """渲染 agentlang 页头：本机身份/角色/群口令、设备名册、pull 队列。"""
    print()
    print(f"  {C.BOLD}agentlang 跨设备互联{C.RESET}")
    print(logo.divider("-"))
    print(f"  本机：{C.GREEN}{R.self_name()}{C.RESET}  角色 "
          f"{C.GREEN}{S.role()}{C.RESET}  群口令 "
          f"{'已配' if P.secret() else C.YELLOW + '未配（不收也不发）' + C.RESET}")
    peers = R.list_peers()
    if not peers:
        print(f"  {C.DIM}agents 组是空的：按 a 加一台设备{C.RESET}")
    for i, p in enumerate(peers, 1):
        mark = "●" if p.get("enabled", True) else "○"
        # host 可能自带端口（[v6]:443），别再拼一次（实测显示成 ...:443:443）
        try:
            hs = T._hosts(p)
            addr = " | ".join("%s:%s" % (h, pt) for h, pt in hs) if hs \
                else "(无地址：等它来取)"
        except Exception:                                    # noqa: BLE001
            addr = ("%s:%s" % (p["host"], p["port"])) if p.get("host") else "(无地址)"
        print(f"  {C.CYAN}{i}{C.RESET} {mark} {p['name']:<10} {addr}"
              f"{('  ' + p['note']) if p.get('note') else ''}")
    items = R.list_outbox(limit=5)
    if items:
        print(f"  {C.DIM}队列（pull 模式排的活）：{C.RESET}")
        for it in items:
            print(f"    - [{it.get('status')}] {it.get('to')}：{str(it.get('text'))[:40]}")


def _agents_lang_action(ch, cfg, R, T) -> str:
    """执行一个 agentlang 子命令；返回 "return" 表示退出菜单。"""
    try:
        if ch in ("q", ""):
            return "return"
        if ch == "a":
            tgt = input("  名字@IP:端口（只写名字=等它来取）> ").strip()
            if not tgt:
                return "continue"
            note = input("  备注（可空）> ").strip()
            if "@" in tgt or ":" in tgt:
                d = R.parse_target(tgt)
                p = R.upsert(d["name"], d["host"], d["port"], note=note)
                print(f"  {C.GREEN}OK 已加：{p['name']} -> {p['host']}:{p['port']}{C.RESET}")
            else:
                p = R.upsert(tgt, "", 0, note=note or "只等它来取（无固定地址）",
                             enabled=False)
                print(f"  {C.GREEN}OK 已记名：{p['name']}（无地址）{C.RESET}")
        elif ch == "r":
            n = input("  删哪台（名字）> ").strip()
            print(f"  {C.GREEN}已删{C.RESET}" if R.remove(n) else f"  {C.YELLOW}名册里没有{C.RESET}")
        elif ch == "e":
            n = input("  启用/停用哪台（名字）> ").strip()
            p = R.get(n)
            if not p:
                print(f"  {C.YELLOW}名册里没有{C.RESET}")
            else:
                R.enable(n, not p.get("enabled", True))
                print(f"  {C.GREEN}已{'停用' if p.get('enabled', True) else '启用'}{C.RESET}")
        elif ch == "p":
            for p in R.list_peers(include_disabled=False):
                r = T.hello(p, timeout=6)
                if r.get("ok"):
                    i = r.get("info") or {}
                    print(f"  {C.GREEN}[在线]{C.RESET} {p['name']:<10} "
                          f"{i.get('platform')}/{i.get('model')}")
                else:
                    print(f"  {C.RED}[离线]{C.RESET} {p['name']:<10} {r.get('error')}")
        elif ch == "t":
            n = input("  委托给哪台（名字）> ").strip()
            p = R.get(n)
            if not p:
                print(f"  {C.YELLOW}名册里没有{C.RESET}")
            else:
                txt = input("  让它做什么 > ").strip()
                print(f"  {C.DIM}发出去等结果…{C.RESET}")
                r = T.delegate(p, txt)
                if r.get("queued"):
                    print(f"  {C.YELLOW}连不上，已排队等它来取（id={r.get('task_id')}）{C.RESET}")
                elif r.get("ok"):
                    print(f"  {C.GREEN}它回了：{C.RESET}"
                          f"{str((r.get('reply') or {}).get('text'))[:400]}")
                else:
                    print(f"  {C.RED}[!!] {r.get('error')}{C.RESET}")
        elif ch == "s":
            n = input("  本机在群里的名字 > ").strip()
            if n:
                from .. import config_loader as _CL
                _CL.set_value("agents", "self_name", n)
                cfg.setdefault("agents", {})["self_name"] = n
                cfgmod_apply = __import__("xlly_harness.config", fromlist=["apply"]).apply
                cfgmod_apply(cfg)
                print(f"  {C.GREEN}OK 本机名字 = {n}{C.RESET}")
        elif ch == "k":
            t = input("  群口令（三台必须一致；空=不改）> ").strip()
            if t:
                from .. import config_loader as _CL
                _CL.set_value("agents", "token", t)
                cfg.setdefault("agents", {})["token"] = t
                print(f"  {C.GREEN}OK 已写群口令{C.RESET}")
        elif ch == "o":
            r = input("  角色（master=主 / worker=从）> ").strip().lower()
            if r in ("master", "worker"):
                from .. import config_loader as _CL
                _CL.set_value("agents", "role", r)
                cfg.setdefault("agents", {})["role"] = r
                print(f"  {C.GREEN}OK 角色 = {r}{C.RESET}")
    except (EOFError, KeyboardInterrupt):
        print()
        return "return"
    except Exception as e:                                   # noqa: BLE001
        print(f"  {C.RED}[!!] {type(e).__name__}: {e}{C.RESET}")
    return "continue"


def _all_settings(cfg):
    """全部设置：按配置段分组，逐项可改，覆盖 config.toml 所有键。"""
    dirty = False
    while True:
        print()
        print(logo.divider("="))
        print(f"  {C.BOLD}全部设置{C.RESET}")
        print(logo.divider("="))
        rows = [f"{C.CYAN}{i}{C.RESET} {name} {C.DIM}({len(items)}项){C.RESET}"
                for i, (name, items) in enumerate(_ALL_SETTINGS, 1)]
        _grid(rows, cols=3, gap=3, min_w=26)
        print()
        print(f"  {C.CYAN}p{C.RESET} 应用预设   {C.CYAN}g{C.RESET} 人格   "
              f"{C.CYAN}v{C.RESET} 查看完整配置   {C.CYAN}s{C.RESET} 保存   "
              f"{C.CYAN}q{C.RESET} 返回")
        print(f"  {C.CYAN}s{C.RESET}  保存并返回")
        print(f"  {C.CYAN}q{C.RESET}  返回（不保存）")
        print()
        try:
            ch = input(f"  {C.BOLD}选择{C.RESET} > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return cfg, dirty
        if ch == "q":
            return cfg, dirty
        if ch in ("s", ""):
            if dirty:
                if config_loader.save(cfg):
                    config.apply(cfg)
                    print(f"  {C.GREEN}OK 已保存并生效{C.RESET}")
                else:
                    print(f"  {C.RED}[!!] 保存失败{C.RESET}")
            else:
                print(f"  {C.DIM}无改动{C.RESET}")
            return cfg, dirty
        if ch == "p":
            cfg, c = _apply_preset(cfg)
            dirty = dirty or c
            continue
        if ch == "g":
            _persona_menu(cfg)
            continue
        if ch == "v":
            _dump_cfg(cfg)
            continue
        if ch.isdigit():
            idx = int(ch)
            if 1 <= idx <= len(_ALL_SETTINGS):
                name, items = _ALL_SETTINGS[idx - 1]
                cfg, c = _edit_group(cfg, name, items)
                dirty = dirty or c
            continue
        print("  [!!] 未知选项")
