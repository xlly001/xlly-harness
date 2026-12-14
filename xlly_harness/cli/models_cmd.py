"""CLI 子命令：/models —— 模型目录。

用法（在 xlly 对话里直接敲）：
  /models                  列当前厂商可用模型，带编号
  /models all              列所有厂商的所有模型（会很长）
  /models providers        列支持的厂商 + 去哪申请 key
  /models use 3            按编号切换
  /models use gpt-4.1      按名字或 id 切换（模糊匹配）
  /models fetch            用自己的 key 拉厂商真实模型列表（真相来源）
  /models add 名字|id      加自定义模型，id 是真正发给接口的那个
  /models add 名字|id|地址  再加自定义端点地址（任何 OpenAI 兼容服务）
  /models key 3 sk-xxx     给第 3 个模型单独存 key 并切过去（编号或名字都行）
                           名字里带空格就改用编号
  /models rm 名字          删掉一个自定义模型
  /models cur              看当前用的是哪个

「名字」和「id」是两码事，这是本命令的设计前提：
  名字 = 给人看的（DeepSeek-V4.1-Flash），进配置、进界面
  id   = 发给接口的（deepseek-flash），写错就 404

[2026-10-26 用户要求「所有模型都能配 key」] 每个模型可以在 [model_keys.<id>]
里单独存一份 key（config.toml 只存 label/base_url，key 落 secrets.toml），
列表里会标「已配置 key / 未配置」并把已配置的排在前面。
"""

from .. import config, config_loader, model_keys, models_catalog as mc
from ..ui import C


def _mark(e):
    """条目后面的标记。"""
    t = []
    if e.vision:
        t.append("视觉")
    if e.source == "custom":
        t.append("自定义")
    elif e.source == "remote":
        t.append("在线")
    elif e.verified:
        t.append("已核对")
    return f"{C.DIM}[{'/'.join(t)}]{C.RESET}" if t else ""


def _ctx(e):
    # 统一用 mc.fmt_ctx，别再各写一份（1M 曾被显示成 976k）
    return C.DIM + "ctx " + mc.fmt_ctx(e.ctx) + C.RESET


def _title(t):
    print()
    print(f"{C.BOLD}{t}{C.RESET}")


def _list(entries, start=1, show_provider=False, key_ids=None):
    """列模型。`key_ids` 非 None 时每行标注「已配置 key / 未配置」。

    已配置 key 的模型**排在前面**（顺序由调用方先排好，这里只负责显示）。
    """
    for i, e in enumerate(entries, start):
        pv = f"{C.DIM}{e.provider:<11}{C.RESET}" if show_provider else ""
        ks = ""
        if key_ids is not None:
            if e.id in key_ids:
                ks = f"  {C.GREEN}已配置 key{C.RESET}"
            else:
                ks = f"  {C.DIM}未配置{C.RESET}"
        print(f"  {C.GREEN}{i:>3}{C.RESET}  {pv}{e.name:<26} "
              f"{C.DIM}id={e.id}{C.RESET}  {_ctx(e)} {_mark(e)}{ks}")
        if e.note:
            print(f"       {C.DIM}{e.note}{C.RESET}")


def _order_by_key(entries, key_ids):
    """已配置 key 的排前面；同组内保持目录原顺序（stable）。"""
    return ([e for e in entries if e.id in key_ids]
            + [e for e in entries if e.id not in key_ids])


def _cur_provider():
    """当前用的是哪一家。

    坑（2026-09-29 实测踩到）：所有 OpenAI 兼容端点（DeepSeek / 智谱 /
    Kimi / 通义 ...）写进配置时 provider 字段一律是 "openai"，
    直接读它会认成 OpenAI 官方，列表就串厂了。
    真正是哪一家只有 model_meta.provider 记着，优先读它。
    """
    cfg = config_loader.load()
    meta = cfg.get("model_meta") or {}
    pk = (meta.get("provider") or "").strip()
    if pk:
        return pk
    pk = cfg.get("provider", "openai")
    return "ollama" if pk == "ollama" else pk


def show_current():
    name, mid, label, ctx, src = mc.current()
    print(f"当前模型：{C.GREEN}{name}{C.RESET}  {C.DIM}(id={mid or '未知'}){C.RESET}")
    print(f"厂商    ：{label}  来源 {src}"
          + (f"  上下文 {ctx}" if ctx else ""))


def cmd_list(which="", all_providers=False):
    show_current()
    key_ids = model_keys.configured_ids()
    if all_providers:
        for pk, label, _, _ in mc.list_providers():
            lst = mc.all_models(pk)
            if not lst:
                continue
            _title(f"{label}  ({pk})")
            _list(_order_by_key(lst, key_ids), key_ids=key_ids)
        print()
        print(f"{C.DIM}内置目录只是参考，厂商上新很快；"
              f"要拿真实列表请跑 /models fetch{C.RESET}")
        return

    pk = _cur_provider()
    info = mc.provider_info(pk)
    lst = mc.all_models(pk)
    _title(f"{info.get('label', pk)} 的模型  ({len(lst)} 个)")
    if not lst:
        print(f"{C.DIM}这个厂商内置目录是空的，"
              f"填好 key 后跑 /models fetch 拉真实列表{C.RESET}")
        return
    # [2026-10-26 用户要求「所有模型都能配 key」] 已配置 key 的排前面
    _list(_order_by_key(lst, key_ids), key_ids=key_ids)
    _n_key = len([e for e in lst if e.id in key_ids])
    print(f"\n{C.DIM}已配置 key：{_n_key} / {len(lst)} 个"
          f"（配 key：/models key 编号 <key>）{C.RESET}")
    if which:
        print(f"{C.DIM}切到第 {which} 个：/models use {which}{C.RESET}")


def cmd_providers():
    _title("支持的厂商")
    for pk, label, base, hint in mc.list_providers():
        n = len(mc.builtin_models(pk))
        print(f"  {C.GREEN}{pk:<12}{C.RESET}{label}  {C.DIM}{n} 个模型{C.RESET}")
        print(f"       {C.DIM}地址 {base or '(自定义填入)'}{C.RESET}")
        print(f"       {C.DIM}key  {hint}{C.RESET}")
    # [2026-09-30] 目录是联网核对的快照，把时效和缺口说清楚，
    # 免得用户以为列表是实时拉取的。
    meta = mc.catalog_meta()
    date = meta.get("researched_at") or "?"
    print()
    print(f"  {C.DIM}目录快照日期：{date}（联网核对；厂商出新模型后可用 "
          f"/models fetch 拉实时列表）{C.RESET}")
    miss = meta.get("not_included") or {}
    if miss:
        print(f"  {C.YELLOW}未收录的厂商（当时官方页取不到，没有瞎填）：{C.RESET}")
        for pk, why in miss.items():
            print(f"    {C.DIM}{pk}：{why}{C.RESET}")


def cmd_use(q):
    if not q:
        print(f"{C.RED}要切到哪个？/models use 编号 或 /models use 名字{C.RESET}")
        return
    pk = _cur_provider()
    target = None
    if q.isdigit():
        lst = mc.all_models(pk)
        idx = int(q)
        if 1 <= idx <= len(lst):
            target = lst[idx - 1]
        else:
            print(f"{C.RED}编号超出范围（当前厂商只有 {len(lst)} 个）{C.RESET}")
            return
    else:
        # 先在当前厂商里找，找不到再全局找
        target = mc.get_model(q, pk) or mc.get_model(q)
    if target is None:
        print(f"{C.RED}目录里没找到 {q}{C.RESET}")
        print(f"{C.DIM}可能是厂商新出的模型，跑 /models fetch 拉一下，"
              f"或用 /models add 名字|id 自己加{C.RESET}")
        return

    ok, msg = mc.activate(target)
    if not ok:
        print(f"{C.RED}{msg}{C.RESET}")
        return
    # 立刻重载，不用重启就生效
    try:
        config.apply(config_loader.load())
    except Exception as e:
        print(f"{C.YELLOW}配置已写，但热加载失败：{e}（重启后生效）{C.RESET}")
    print(f"{C.GREEN}{msg}{C.RESET}")


def cmd_fetch(api_key=""):
    pk = _cur_provider()
    info = mc.provider_info(pk)
    cfg = config_loader.load()
    sec = cfg.get("ollama" if pk == "ollama" else "openai", {}) or {}
    key = api_key or sec.get("api_key", "") or ("ollama" if pk == "ollama" else "")
    if not key:
        print(f"{C.RED}当前厂商 {info.get('label', pk)} 还没有 key{C.RESET}")
        print(f"{C.DIM}先跑 /setup 填 key，再回来 fetch{C.RESET}")
        return
    base = sec.get("base_url") or info.get("base_url")
    print(f"{C.DIM}正在拉取 {base}/models ...{C.RESET}")
    ok, res = mc.fetch_models(pk, key, base)
    if not ok:
        print(f"{C.RED}拉取失败：{res}{C.RESET}")
        print(f"{C.DIM}有些厂商不开放 /models 接口，这种就只能用内置目录"
              f"或 /models add 手动加{C.RESET}")
        return
    _title(f"{info.get('label', pk)} 真实可用模型  ({len(res)} 个)")
    _list(res, key_ids=model_keys.configured_ids())
    print(f"\n{C.DIM}这是接口亲自返回的列表，比内置目录可信。"
          f"直接 /models use 名字 就能切；配 key：/models key 编号 <key>{C.RESET}")


def _resolve_for_key(q):
    """把「编号 / 名字 / id」解析成一条 ModelEntry；解析不了返回 None。"""
    q = (q or "").strip()
    if not q:
        return None
    pk = _cur_provider()
    if q.isdigit():
        lst = mc.all_models(pk)
        idx = int(q)
        if 1 <= idx <= len(lst):
            return lst[idx - 1]
        return None
    return mc.get_model(q, pk) or mc.get_model(q)


def cmd_key(spec):
    """`/models key <编号|名字> <key>`：给这个模型单独存 key 并切过去。

    - key 取**最后一个空格之后**的整段（API key 里没有空格；名字里可能有），
      前面整段当编号/名字。
    - 同时把 label / base_url 一并记进 [model_keys.<id>]（有就存）。
    - 保存后把它设为当前模型，同步 [openai] 的 model/base_url/api_key，
      于是老路径（配置读 openai.*）立刻生效，不用重启。
    - 输出**不含 key 明文**。
    """
    spec = (spec or "").strip()
    if not spec:
        print(f"{C.YELLOW}用法：/models key <编号|名字> <key>{C.RESET}")
        print(f"{C.DIM}例：/models key 3 sk-xxxx"
              f"    或   /models key deepseek-flash sk-xxxx{C.RESET}")
        return
    if " " not in spec and "\t" not in spec:
        # 只给了模型：给出它的 key 状态与下一步提示，不要让人以为已经配置成功
        e = _resolve_for_key(spec)
        if e is None:
            print(f"{C.RED}目录里没找到 {spec}{C.RESET}")
            print(f"{C.DIM}新模型先用 /models add 名字|id|地址 加进来{C.RESET}")
            return
        print(f"{C.GREEN}{e.name}{C.RESET}  "
              f"{model_keys.masked(e.id)}"
              f"  {C.DIM}id={e.id}{C.RESET}")
        print(f"{C.DIM}配 key：/models key {spec} <key>{C.RESET}")
        return
    q, key = spec.rsplit(None, 1)
    key = key.strip()
    if not key:
        print(f"{C.RED}key 不能为空{C.RESET}")
        return
    e = _resolve_for_key(q)
    if e is None:
        print(f"{C.RED}目录里没找到 {q}{C.RESET}")
        print(f"{C.DIM}新模型先用 /models add 名字|id|地址 加进来，"
              f"再用 /models key {q} <key>{C.RESET}")
        return
    base = mc.entry_alias_url(e) or mc.provider_info(e.provider).get("base_url", "")
    ok, msg = model_keys.activate_with_key(e.id, key, base_url=base,
                                           label=e.name or e.id)
    if not ok:
        print(f"{C.RED}{msg}{C.RESET}")
        return
    # 立刻热加载，不用重启就生效（与 cmd_use 同口径）
    try:
        config.apply(config_loader.load())
        try:
            config.refresh_model_ids()
        except Exception:                                    # noqa: BLE001
            pass
    except Exception as ex:                                  # noqa: BLE001
        print(f"{C.YELLOW}配置已写，但热加载失败：{ex}（重启后生效）{C.RESET}")
    print(f"{C.GREEN}{msg}{C.RESET}")
    print(f"{C.DIM}这个 key 只属于当前模型；换模型再切回来会用它自己的 key{C.RESET}")


def cmd_add(spec):
    if not spec:
        print(f"{C.YELLOW}用法：/models add 显示名|接口id"
              f"   或   /models add 显示名|接口id|端点地址{C.RESET}")
        print(f"{C.DIM}例：/models add 我的中转|gpt-4o-mini|https://xx.com/v1{C.RESET}")
        return
    parts = [p.strip() for p in spec.split("|")]
    if len(parts) < 2:
        print(f"{C.RED}名字和 id 要分开给，中间用竖线隔开{C.RESET}")
        print(f"{C.DIM}例：/models add 我的模型|gpt-4o-mini{C.RESET}")
        return
    name, mid = parts[0], parts[1]
    base = parts[2] if len(parts) > 2 else ""
    ctx = parts[3] if len(parts) > 3 else ""
    pk = _cur_provider()
    if base:
        pk = "custom"
    try:
        ctxv = int(ctx) if ctx else 0
    except ValueError:
        ctxv = 0
    ok, msg = mc.save_custom(name=name, model_id=mid, provider=pk,
                             base_url=base, ctx=ctxv)
    print(f"{C.GREEN if ok else C.RED}{msg}{C.RESET}")
    if ok:
        print(f"{C.DIM}现在 /models 就能看到它，/models use {name} 切过去{C.RESET}")


def cmd_rm(q):
    if not q:
        print(f"{C.RED}要删哪个？/models rm 名字{C.RESET}")
        return
    # [2026-10-26] 自定义模型被删时，连带清掉它单独存的 key，
    # 免得 [model_keys] 里留孤儿条目（下次同名 id 会莫名「已配置」）。
    try:
        for e in mc.custom_models():
            if q in (e.alias, e.name, e.id):
                model_keys.forget(e.id)
                break
    except Exception:                                        # noqa: BLE001
        pass
    ok, msg = mc.delete_custom(q)
    print(f"{C.GREEN if ok else C.RED}{msg}{C.RESET}")


def handle(arg1, arg2):
    op = (arg1 or "").strip().lower()
    if op in ("", "list", "ls"):
        cmd_list(all_providers=False)
    elif op == "all":
        cmd_list(all_providers=True)
    elif op == "providers":
        cmd_providers()
    elif op in ("use", "set"):
        cmd_use(arg2)
    elif op == "key":
        cmd_key(arg2)
    elif op == "fetch":
        cmd_fetch(arg2)
    elif op == "add":
        cmd_add(arg2)
    elif op in ("rm", "del", "remove"):
        cmd_rm(arg2)
    elif op in ("cur", "current"):
        show_current()
    else:
        # 直接 /models gpt-4.1 也当切换用，手快的人常这么敲
        cmd_use(arg1)
