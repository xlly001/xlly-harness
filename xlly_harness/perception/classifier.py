"""通知分类：验证码 / 重要 / 垃圾 / 普通。"""
import re

# 验证码：4-8 位数字 + 关键词
CODE_PATTERNS = [
    re.compile(r"验证码[^\d]{0,6}(\d{4,8})"),
    re.compile(r"校验码[^\d]{0,6}(\d{4,8})"),
    re.compile(r"动态密码[^\d]{0,6}(\d{4,8})"),
    re.compile(r"(?:code|Code|CODE)[^\d]{0,6}(\d{4,8})"),
    re.compile(r"^\s*(\d{4,6})\s*$"),  # 整条只是数字
]

# 重要关键词
IMPORTANT_KEYWORDS = [
    "会议", "面试", "预约", "取消", "退款", "退票",
    "银行", "转账", "支付", "扣款", "到账", "余额",
    "订单", "快递", "派送", "签收", "取件",
    "紧急", "警报", "报警", "密码", "登录", "异常",
    "日程", "提醒", "待办",
]

# 垃圾关键词
SPAM_KEYWORDS = [
    "优惠", "红包", "领券", "秒杀", "限时", "抢购",
    "折扣", "抽奖", "免费领", "点击领取", "转发",
    "推荐您", "广告",
]


def classify(n):
    """返回 (kind, code_or_none)。
    kind: verify_code / important / spam / normal
    """
    title = (n.get("title") or "") + " " + (n.get("content") or "")
    text = (n.get("content") or "") + " " + (n.get("title") or "")
    pkg = (n.get("packageName") or "").lower()

    # 1. 验证码
    for pat in CODE_PATTERNS:
        m = pat.search(text)
        if m:
            code = m.group(1)
            # 附近必须有"验证/校验/密码/code"上下文，或整条就是数字
            ctx = text[max(0, m.start()-20):m.end()+20].lower()
            if any(k in ctx for k in
                   ("验证", "校验", "动态", "code", "验证码",
                    "verification", "otp", "pin")):
                return "verify_code", code
            # 整条只是数字
            if re.match(r"^\s*\d{4,6}\s*$", text.strip()):
                return "verify_code", code

    # 2. 垃圾
    for kw in SPAM_KEYWORDS:
        if kw in title:
            return "spam", None

    # 3. 重要
    # 银行/支付类包名直接判重要
    if any(k in pkg for k in ("bank", "wallet", "pay", "alipay",
                              "wechat", "tencent.mm", "dingtalk",
                              "calendar")):
        return "important", None
    for kw in IMPORTANT_KEYWORDS:
        if kw in title:
            return "important", None

    return "normal", None


def summarize(n, max_len=80):
    """把通知压成一行摘要。"""
    pkg = (n.get("packageName") or "").split(".")[-1]
    title = (n.get("title") or "").strip()
    content = (n.get("content") or "").strip()
    text = f"[{pkg}] {title}"
    if content and content != title:
        text += f" — {content[:max_len]}"
    return text[:200]
