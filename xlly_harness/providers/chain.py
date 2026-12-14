"""Provider 故障转移链。读 cfg.providers.chain，返回可用端点的有序列表。"""
from .. import logger


def _make_spec(name, base_url, api_key, model, vision_model=""):
    return {
        "name": name,
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
        "vision_model": vision_model or model,
    }


def _spec_from_vendor_table(p, name):
    """从 `[providers.<厂商>]` 凭据表构造 spec；不是凭据表则返回 None。

    [2026-10-04 修] `[providers]` 节同时是 config_loader 的**按厂商凭据库**
    （PROVIDER_CREDS_SECTION="providers"，写成 [providers.deepseek]
    api_key/base_url，见 config_loader.py:73,110-137）。
    而原实现只认 openai / ollama / providers.custom，于是最自然的写法

        [providers]
        chain = ["deepseek", "xiaomi"]

    会被判成「未知 provider 引用」并跳过 —— 也就是说这条链**无法引用应用
    自己已经存好的凭据**，功能等于配不起来。这里补上凭据表的解析。
    """
    t = p.get(name)
    if not isinstance(t, dict):
        return None
    if not (t.get("base_url") or t.get("api_key")):
        return None
    return _make_spec(name, t.get("base_url", ""), t.get("api_key", ""),
                      t.get("model", ""), t.get("vision_model", ""))


def _customs_of(p):
    """把 providers.custom 归一成 {name: dict}。

    [2026-10-04 修] 原实现只接受「list of dict」。而 TOML 里更自然的写法是
    表形式 `[providers.custom.x]`，那会给出 dict —— 原代码会在这里抛
    `TypeError: string indices must be integers`（迭代 dict 得到的是键字符串）。
    两种形态都接受。
    """
    raw = p.get("custom") or {}
    if isinstance(raw, dict):
        out = {}
        for name, body in raw.items():
            if isinstance(body, dict):
                body = dict(body)
                body.setdefault("name", name)
                out[name] = body
        return out
    if isinstance(raw, list):
        out = {}
        for c in raw:
            if isinstance(c, dict) and c.get("name"):
                out[c["name"]] = c
        return out
    return {}


def build_chain(cfg):
    p = cfg.get("providers") or {}
    chain_specs = p.get("chain") or []

    specs = []
    if not chain_specs:
        provider = cfg.get("provider", "openai")
        if provider == "ollama":
            o = cfg.get("ollama", {})
            specs.append(_make_spec("ollama", o.get("base_url", ""), "ollama",
                                     o.get("model", ""), o.get("vision_model", "")))
        else:
            o = cfg.get("openai", {})
            specs.append(_make_spec("openai", o.get("base_url", ""),
                                     o.get("api_key", ""),
                                     o.get("model", ""), o.get("vision_model", "")))
        return specs

    customs = _customs_of(p)
    for item in chain_specs:
        if isinstance(item, str):
            if item == "openai":
                o = cfg.get("openai", {})
                specs.append(_make_spec("openai", o.get("base_url", ""),
                                         o.get("api_key", ""),
                                         o.get("model", ""), o.get("vision_model", "")))
            elif item == "ollama":
                o = cfg.get("ollama", {})
                specs.append(_make_spec("ollama", o.get("base_url", ""), "ollama",
                                         o.get("model", ""), o.get("vision_model", "")))
            elif item in customs:
                c = customs[item]
                specs.append(_make_spec(c.get("name", item),
                                         c.get("base_url", ""),
                                         c.get("api_key", ""),
                                         c.get("model", ""),
                                         c.get("vision_model", "")))
            else:
                # 回退：把它当 [providers.<厂商>] 凭据表（deepseek / xiaomi ...）
                spec = _spec_from_vendor_table(p, item)
                if spec:
                    specs.append(spec)
                else:
                    logger.log(f"未知 provider 引用：{item}"
                               f"（既不是 openai/ollama/custom，也没有 "
                               f"[providers.{item}] 凭据表）")
        elif isinstance(item, dict):
            specs.append(_make_spec(item.get("name", "custom"),
                                     item.get("base_url", ""),
                                     item.get("api_key", ""),
                                     item.get("model", ""),
                                     item.get("vision_model", "")))
    return specs


def validate_chain(cfg):
    """校验 `providers.chain` 配置是否真的能生效（离线、只读、结构化）。

    为什么单独做：链写错时 `build_chain` 只是 log 一句、静默少一项——
    用户以为配了故障转移，实际只有一个 provider（甚至 0 个）。这里把
    「哪些项无效、为什么」如实返回，供 `xlly doctor` 与测试使用。

    返回：
      {"ok": bool,          有效项 >= 2 才算「故障转移已启用」
       "enabled": bool,     配置了 chain 且 >=1 项
       "specs": n,          能构造出的有效 spec 数
       "names": [...],      有效项名字（按顺序）
       "issues": [...],     每项问题的人读说明
       "hint": str}         怎么修（无问题时为空）
    """
    p = (cfg or {}).get("providers") or {}
    raw = p.get("chain") or []
    issues = []
    if not isinstance(raw, list):
        return {"ok": False, "enabled": False, "specs": 0, "names": [],
                "issues": ["providers.chain 必须是数组（如 "
                           "chain = [\"deepseek\", \"xiaomi\"]）"],
                "hint": "把 chain 改成字符串数组；字符串项对应 "
                        "[providers.<名字>] 凭据表或 openai/ollama/custom"}
    if not raw:
        return {"ok": True, "enabled": False, "specs": 0, "names": [],
                "issues": [], "hint": ""}
    customs = _customs_of(p)
    names = []
    for i, item in enumerate(raw):
        tag = "第 %d 项" % (i + 1)
        if isinstance(item, dict):
            nm = str(item.get("name") or "custom")
            if not (item.get("base_url") and item.get("api_key")):
                issues.append("%s（内联 %s）缺少 base_url 或 api_key"
                              % (tag, nm))
            else:
                names.append(nm)
            continue
        if not isinstance(item, str) or not item.strip():
            issues.append("%s 不是有效名字（应为字符串）" % tag)
            continue
        name = item.strip()
        if name == "openai":
            o = cfg.get("openai") or {}
            if not (o.get("base_url") and o.get("api_key")):
                issues.append("%s openai 缺 base_url 或 api_key"
                              "（看 [openai] 节）" % tag)
            else:
                names.append(name)
        elif name == "ollama":
            o = cfg.get("ollama") or {}
            if not o.get("base_url"):
                issues.append("%s ollama 缺 base_url（看 [ollama] 节）" % tag)
            else:
                names.append(name)
        elif name in customs:
            c = customs[name]
            if not (c.get("base_url") and c.get("api_key")):
                issues.append("%s 自定义 %s 缺 base_url 或 api_key"
                              "（看 [providers.custom.%s]）" % (tag, name, name))
            else:
                names.append(name)
        else:
            spec = _spec_from_vendor_table(p, name)
            if spec and spec.get("base_url") and spec.get("api_key"):
                names.append(name)
            elif isinstance(p.get(name), dict):
                # 凭据表存在但字段不全：说清缺什么，别笼统叫「未知名」
                issues.append("%s [providers.%s] 缺 base_url 或 api_key"
                              % (tag, name))
            else:
                issues.append("%s 未知 provider `%s`：既不是 openai/ollama/"
                              "custom，也没有 [providers.%s] 凭据表"
                              % (tag, name, name))
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        issues.append("重复的 provider 名字：%s（重复项不会带来额外容错）"
                      % "、".join(dup))
    enabled = bool(raw)
    specs = len(names)
    ok = specs >= 2 and not issues
    return {
        "ok": ok,
        "enabled": enabled,
        "specs": specs,
        "names": names,
        "issues": issues,
        "hint": ("" if ok else
                 "修好上面的项；链里至少要有 2 个有效 provider 才会启用"
                 "故障转移（只有 1 个时等价于直连）"),
    }


class FailoverChain:
    def __init__(self, specs):
        self.specs = specs or []
        self.current = 0

    def ordered(self):
        if not self.specs:
            return []
        n = len(self.specs)
        return [self.specs[(self.current + i) % n] for i in range(n)]

    def current_spec(self):
        if not self.specs:
            return None
        return self.specs[self.current]

    def mark_success(self, name):
        for i, s in enumerate(self.specs):
            if s["name"] == name:
                self.current = i
                return

    def advance(self):
        """前进到下一个 provider，返回其名字。用于失败转移。

        [2026-10-04 新增] 原先只有 mark_success（成功后钉住），没有「失败后
        前进」的入口 —— 就算有人把链接进调用路径，也没有办法切换。
        """
        if not self.specs:
            return "?"
        self.current = (self.current + 1) % len(self.specs)
        return self.current_name()

    def current_name(self):
        s = self.current_spec()
        return s["name"] if s else "?"
