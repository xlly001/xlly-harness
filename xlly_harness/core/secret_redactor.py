# -*- coding: utf-8 -*-
"""敏感信息脱敏（secret_redactor）：扫描 -> 定位 -> 掩码，不改原文结构。

为什么需要它
------------
日志、错误回显、证据文件、模型上下文都可能把 API key、私钥、邮箱、手机号、
身份证号带出去；一旦写进日志就不可撤销。本模块只做一件事：把一段文本里
已知形态的敏感片段换成「首尾各留 2–4 字符 + ``***``」的掩码，并如实报告
每处命中的类别与偏移，供上层决定打码、拒写还是只计数。

三条硬性质（对应 ``tests/secret_redactor_test.py``）
---------------------------------------------------
1. **幂等**：``redact(redact(x)[0])`` 与 ``redact(x)[0]`` 逐字节相同，
   第二次命中数为 0。靠两道闸：① ``***`` 不属于任何规则的字符集；
   ② :func:`find_hits` 显式跳过含 ``***`` 的候选片段。
2. **不可逆**：掩码只留首尾各 ≤4 字符，中间固定 3 个星号（不泄漏原文长度）；
   本模块不打印、不写盘、不把原文放进异常消息。
3. **可解释**：每个命中是 ``(类别, (起, 止), 掩码)``，偏移相对**原文**。

六类覆盖与阈值取舍
------------------
* ``pem``：``-----BEGIN ... PRIVATE KEY-----`` 到对应 ``END`` 的整块；
* ``url_token``：``?token=`` / ``&token=`` 查询参数的值（值 ≥6 字符）；
* ``api_key``：厂商前缀（``sk-`` / ``ghp_`` / ``AKIA`` / ``AIza`` / JWT）
  或带上下文的赋值（``token=`` / ``api_key:``，值 ≥16 字符）；
* ``email`` / ``phone`` / ``id_card``：结构可判定的编号。

为什么 ``api_key`` 必须绑上下文
-------------------------------
不绑上下文的「高熵长串」规则会把 Git 短提交号（7–8 位十六进制）、普通英文
长单词、纯数字时间戳全部误杀；只认上下文又会漏掉裸奔的 ``sk-...``。所以两条
腿都要：**厂商前缀** 或 **赋值上下文**，二者都不满足就不判命中。宁可漏报，
不可误报——漏报能加规则补，误报会让用户不再相信脱敏结果。

重叠处理
--------
身份证号天然含 11 位手机号形态的子串（``11010519491231002X`` 里的
``19491231002``），URL 参数也会被通用赋值规则二次命中。规则按
:data:`_RULES` 的顺序收集候选，再按「起点升序、同起点长者优先、再按规则
顺序」贪心取不重叠区间；被覆盖的候选丢弃（是去重，不是错误）。

用户可见文案
------------
类别标签与汇总句走 i18n key（``core.secret_redactor.*``），代码只留 key 与
本模块 zh/en 兜底表 :data:`_FALLBACK`；正式 10 语种词条见交付说明，**不写进
语种文件**，避免与并行线争抢 ``i18n.py`` / ``i18n_data/*``。

零第三方依赖；无平台分支；不写盘、不打印；纯标准库文本逻辑。
"""
from __future__ import annotations

import re
from typing import NamedTuple, Tuple

__all__ = [
    "KINDS",
    "Hit",
    "find_hits",
    "redact",
    "category_label",
    "summary",
]

#: 掩码中间的固定标记；也是幂等闸门（见模块文档第 1 条）。
MASK_MARK = "***"

KIND_API_KEY = "api_key"
KIND_PEM = "pem"
KIND_EMAIL = "email"
KIND_PHONE = "phone"
KIND_ID_CARD = "id_card"
KIND_URL_TOKEN = "url_token"

#: 六类，顺序即对外展示顺序（与需求列举顺序一致）。
KINDS = (KIND_API_KEY, KIND_PEM, KIND_EMAIL, KIND_PHONE, KIND_ID_CARD,
         KIND_URL_TOKEN)

# ── 规则 ──────────────────────────────────────────────────────
#: PEM 私钥块：从 BEGIN 到 END 的整段（可跨行，非贪婪）。
_RE_PEM = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL)

#: URL 查询参数里的 token：值字符集刻意排除 ``*``，掩码后天然不再命中。
_RE_URL_TOKEN = re.compile(
    r"(?P<prefix>[?&;](?:access_)?token=)(?P<value>[A-Za-z0-9._~+/=-]{6,})",
    re.IGNORECASE)

#: 厂商前缀类密钥；前缀本身足够特异，不需要额外上下文。
_RE_API_KEY_PREFIX = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-[A-Za-z0-9_-]{16,}"
    r"|sk_live_[A-Za-z0-9]{16,}"
    r"|gh[pous]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{22,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
    r")")

#: 赋值上下文：``token=...`` / ``api_key: ...`` / ``password=...``，值 ≥16。
#: 这个长度门槛就是「Git 短提交号 / 普通英文单词」不被误伤的分界线。
_RE_API_KEY_ASSIGN = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:api[_-]?key|access[_-]?key|secret[_-]?key|client[_-]?secret"
    r"|access[_-]?token|auth[_-]?token|refresh[_-]?token"
    r"|password|passwd|secret|token)"
    r"\s*[:=]\s*['\"]?(?P<value>[A-Za-z0-9._~+/=-]{16,})['\"]?",
    re.IGNORECASE)

#: Authorization: Bearer <token>；值 ≥16，同样避开普通句子。
_RE_BEARER = re.compile(
    r"\bBearer\s+(?P<value>[A-Za-z0-9._~+/=-]{16,})", re.IGNORECASE)

#: 邮箱：本地部分 + 至少一段域名 + 2–24 位字母后缀。
_RE_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])"
    r"[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,24}"
    r"(?![A-Za-z0-9-])")

#: 18 位身份证（含地区码 + 出生日期结构 + 顺序码 + 校验位）。
_RE_ID18 = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:18|19|20)\d{2}"
    r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")

#: 15 位旧版身份证（无校验位）。
_RE_ID15 = re.compile(
    r"(?<!\d)[1-9]\d{7}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}(?!\d)")

#: 中国大陆手机号：可带 +86，数字间允许单个空格/短横线；两侧不得再连数字，
#: 这样 13 位时间戳、18 位身份证里的 11 位子串都不会被当成手机号。
_RE_PHONE = re.compile(
    r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d(?:[-\s]?\d){8}(?!\d)")

#: 规则顺序 = 同起点时的优先级（前者优先）。URL 参数排在通用赋值之前，
#: 是为了让 ``?token=`` 这个上下文完整保留在掩码里。
_RULES = (
    (KIND_PEM, _RE_PEM),
    (KIND_URL_TOKEN, _RE_URL_TOKEN),
    (KIND_API_KEY, _RE_API_KEY_PREFIX),
    (KIND_API_KEY, _RE_BEARER),
    (KIND_API_KEY, _RE_API_KEY_ASSIGN),
    (KIND_EMAIL, _RE_EMAIL),
    (KIND_ID_CARD, _RE_ID18),
    (KIND_ID_CARD, _RE_ID15),
    (KIND_PHONE, _RE_PHONE),
)

#: 各类别保留的首尾字符数（需求要求 2–4）。
_MASK_KEEP = {
    KIND_API_KEY: 4,
    KIND_PEM: 4,
    KIND_EMAIL: 2,
    KIND_PHONE: 3,
    KIND_ID_CARD: 3,
    KIND_URL_TOKEN: 2,
}

# ── i18n（key + 本地 zh/en 兜底；正式词条见交付说明） ──────────
_KIND_KEYS = {
    KIND_API_KEY: "core.secret_redactor.kind.api_key",
    KIND_PEM: "core.secret_redactor.kind.pem",
    KIND_EMAIL: "core.secret_redactor.kind.email",
    KIND_PHONE: "core.secret_redactor.kind.phone",
    KIND_ID_CARD: "core.secret_redactor.kind.id_card",
    KIND_URL_TOKEN: "core.secret_redactor.kind.url_token",
}

_FALLBACK = {
    "core.secret_redactor.kind.api_key": {
        "zh": "API 密钥/令牌", "en": "API key/token"},
    "core.secret_redactor.kind.pem": {
        "zh": "私钥 PEM 块", "en": "private-key PEM block"},
    "core.secret_redactor.kind.email": {
        "zh": "邮箱地址", "en": "email address"},
    "core.secret_redactor.kind.phone": {
        "zh": "手机号", "en": "phone number"},
    "core.secret_redactor.kind.id_card": {
        "zh": "身份证号", "en": "ID card number"},
    "core.secret_redactor.kind.url_token": {
        "zh": "URL 令牌参数", "en": "URL token parameter"},
    "core.secret_redactor.summary": {
        "zh": "已脱敏 {n} 处敏感信息", "en": "Redacted {n} sensitive item(s)"},
    "core.secret_redactor.summary.none": {
        "zh": "未发现敏感信息", "en": "No sensitive items found"},
}


def _msg(key, **kw):
    """取 i18n 文案；键未合并时退回本模块 zh/en 兜底，不返回裸 key。"""
    text = None
    try:
        from ..i18n import t          # 延迟导入：避免与 config 形成导入环
        got = t(key, **kw)
        if got and got != key:
            text = got
    except Exception:                  # noqa: BLE001 - i18n 故障不能拖垮脱敏
        text = None
    if text is None:
        item = _FALLBACK.get(key) or {}
        text = item.get("zh") or item.get("en") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


# ── 数据结构 ──────────────────────────────────────────────────

class Hit(NamedTuple):
    """一处命中：``(类别, 起止偏移, 掩码文本)``，可按三元组直接解包。"""

    kind: str
    span: Tuple[int, int]
    mask: str

    @property
    def start(self) -> int:
        return self.span[0]

    @property
    def end(self) -> int:
        return self.span[1]


# ── 掩码 ──────────────────────────────────────────────────────

def _mask(text, keep):
    """保留首尾各 ``keep`` 个字符，中间固定 ``***``（不泄漏原文长度）。

    ``keep`` 会被压到 ``(n - 1) // 2`` 以内，保证首尾不重叠；极短串退化为
    只留一个头字符，仍不含原文中段。
    """
    n = len(text)
    keep = max(1, min(int(keep), (n - 1) // 2))
    return text[:keep] + MASK_MARK + text[-keep:]


def _mask_match(text, kind, match):
    """按类别生成掩码；有 ``value`` 分组时只掩值，保留键名/协议前缀。"""
    keep = _MASK_KEEP.get(kind, 2)
    try:
        vs, ve = match.start("value"), match.end("value")
    except IndexError:                 # 该规则没有 value 分组
        return _mask(match.group(0), keep)
    if vs < 0 or ve < 0:
        return _mask(match.group(0), keep)
    return text[match.start():vs] + _mask(text[vs:ve], keep) + text[ve:match.end()]


# ── 主入口 ────────────────────────────────────────────────────

def find_hits(text):
    """返回全部命中（按起点升序、互不重叠）；非 ``str`` 入参抛 ``TypeError``。

    异常消息只带类型名，不带任何原文片段（不可逆要求）。
    """
    if not isinstance(text, str):
        raise TypeError(
            "secret_redactor.find_hits() expects str, got %r"
            % type(text).__name__)
    cands = []
    for order, (kind, regex) in enumerate(_RULES):
        for match in regex.finditer(text):
            if MASK_MARK in match.group(0):      # 幂等闸门①：已脱敏不再处理
                continue
            cands.append((match.start(), -match.end(), order, kind, match))
    # 起点升序 -> 同起点长者优先 -> 再按规则顺序，保证结果确定可复现。
    cands.sort(key=lambda c: (c[0], c[1], c[2]))
    hits = []
    last_end = -1
    for start, neg_end, _order, kind, match in cands:
        end = -neg_end
        if start < last_end:                     # 被更长/更靠前的命中覆盖
            continue
        hits.append(Hit(kind, (start, end), _mask_match(text, kind, match)))
        last_end = end
    return hits


def redact(text):
    """返回 ``(脱敏后文本, 命中列表)``；无命中时原样返回同一对象。"""
    hits = find_hits(text)
    if not hits:
        return text, hits
    parts = []
    pos = 0
    for hit in hits:
        parts.append(text[pos:hit.start])
        parts.append(hit.mask)
        pos = hit.end
    parts.append(text[pos:])
    return "".join(parts), hits


# ── 展示（全部走 i18n key） ────────────────────────────────────

def category_label(kind):
    """类别的本地化标签；未知类别原样返回，便于日志排查。"""
    key = _KIND_KEYS.get(kind)
    return _msg(key) if key else str(kind)


def summary(hits):
    """一句话汇总：``已脱敏 N 处敏感信息`` / ``未发现敏感信息``。"""
    n = len(hits)
    if n <= 0:
        return _msg("core.secret_redactor.summary.none")
    return _msg("core.secret_redactor.summary", n=n)
