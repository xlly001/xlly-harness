# -*- coding: utf-8 -*-
"""配置面脱敏：占位符标记、识别与「键名即密钥」判定（唯一实现）。

为什么单独一个模块
------------------
`config_loader` 已经逼近单文件 1200 行的静态门禁（`tests/code_budget_test.py`），
把新增的遮罩规则放进去会把一个原本合规的文件推过线。这里只放纯函数，
`config_loader` 原样 re-export `mask_secret / redact / REDACTED_PREFIX` 等，
调用方不需要改导入路径，脱敏实现仍然只有这一份。

背景（B7 配置面 P0）
--------------------
1. `export_config` 导出的是 `mask_secret()` 之后的形状（如 `sk-REA...7890`），
   它和真 key 在文件里长得一样；用户「先导出再导入」就把真 key 覆盖成占位符。
2. 解决方式：导出侧给遮罩值加 `REDACTED_PREFIX`；写入侧（`set_value` /
   `save_overlay`）无条件拒绝占位符。旧导出文件没有前缀，按 13 字符
   `xxxxxx...xxxx` 形态识别，避免历史文件回灌。

与 `sec_secrets` 的关系
-----------------------
`sec_secrets` 按**文件路径**判高敏（`data/`、`*.toml`、`*.env`）；配置面没有
文件路径可判（config.toml / secrets.toml 整份都是受保护文件），所以这里按
**键名**判：`api_key` / `token` / `password` 等。原则一致——高敏值一律遮罩，
且不提供"显示明文"的开关。普通配置项（`temperature`、`max_tokens` 等）不遮。
"""

REDACTED_PREFIX = "__XLLY_REDACTED__"

# 键名即密钥：只认独立的 token / password 等，不认 `max_tokens` 这种普通数值键。
_SECRET_KEYS = {
    "api_key", "apikey", "access_key", "secret_key", "private_key",
    "token", "password", "passwd", "secret",
}
_SECRET_SUFFIXES = (
    "_api_key", "_access_key", "_secret_key", "_private_key",
    "_token", "_password", "_passwd", "_secret",
)


def mask_secret(value):
    """把敏感值变成可辨认但不可用的占位符。"""
    s = str(value or "")
    if not s:
        return ""
    if len(s) > 12:
        return s[:6] + "..." + s[-4:]
    return "***"


def is_secret_key(name):
    """键名是否属于「值应当遮罩」的密钥类。"""
    k = str(name or "").strip().lower()
    if not k:
        return False
    return k in _SECRET_KEYS or k.endswith(_SECRET_SUFFIXES)


def is_placeholder(value):
    """值是否是脱敏占位符（新标记 / 旧 mask_secret 形态 / 短值 ***）。"""
    s = str(value if value is not None else "").strip()
    if not s:
        return False
    if s.startswith(REDACTED_PREFIX):
        return True
    if s in ("***", "****"):
        return True
    # 旧 mask_secret：前 6 位 + "..." + 后 4 位，恰好 13 字符
    return len(s) == 13 and s[6:9] == "..."


def mask_value(value, mark=False):
    """遮罩单个值；mark=True 时加不可回灌标记（导出专用）。"""
    s = str(value if value is not None else "")
    if not s:
        return s
    if s.startswith(REDACTED_PREFIX):
        return s
    m = mask_secret(s)
    return (REDACTED_PREFIX + m) if mark else m


def find_placeholders(node, prefix=""):
    """递归找出占位符所在路径，返回 ["openai.api_key", ...]。"""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            p = (prefix + "." + str(k)) if prefix else str(k)
            out.extend(find_placeholders(v, p))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out.extend(find_placeholders(v, prefix + "[" + str(i) + "]"))
    elif is_placeholder(node):
        out.append(prefix or "(根)")
    return out


def redact_tree(node, mark=False):
    """递归遮罩「键名即密钥」的字符串值。

    替代原来只认 providers/model_keys 两处的硬编码循环：`agents.token` 这类
    扁平密钥、以及以后新增的嵌套凭据都能覆盖到。
    """
    if isinstance(node, dict):
        for k, v in list(node.items()):
            if isinstance(v, str) and v and is_secret_key(k):
                node[k] = mask_value(v, mark)
            else:
                redact_tree(v, mark)
    elif isinstance(node, list):
        for v in node:
            redact_tree(v, mark)
