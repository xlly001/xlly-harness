"""定时任务的中文自然语言解析。

把「每天八点」「每周一 10:00」「一小时后」「明天九点半」「每 30 分钟」
这类口语描述，转成 scheduler.expr 支持的标准表达式：

    daily HH:MM          每天固定时刻
    weekly mon HH:MM     每周某天固定时刻
    hourly               每整点
    every Nm / every Nh  每 N 分钟 / 小时
    once YYYY-MM-DD HH:MM  一次性

标准表达式直接透传（如 daily 08:00）。
"""
import re
from datetime import datetime, timedelta

_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
       "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_NUM_CHARS = "0-9零〇一二两三四五六七八九十"

_WD = {"一": "mon", "二": "tue", "三": "wed", "四": "thu",
       "五": "fri", "六": "sat", "日": "sun", "天": "sun"}

_EXPR_RE = re.compile(
    r"^(every\s+\d+\s*[mh]|hourly|daily\s+\d{1,2}:\d{2}"
    r"|weekly\s+(?:mon|tue|wed|thu|fri|sat|sun)\s+\d{1,2}:\d{2}"
    r"|once\s+\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2})$")


def _num(s):
    """中文/阿拉伯数字转 int（支持 0-99，如 八 / 十 / 十五 / 二十三 / 30）。"""
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if "十" in s:
        parts = s.split("十")
        if len(parts) != 2:
            return None
        left, right = parts
        tens = 1 if left == "" else _CN.get(left)
        if tens is None:
            return None
        if right == "":
            return tens * 10
        ones = _CN.get(right)
        if ones is None:
            return None
        return tens * 10 + ones
    if len(s) == 1:
        return _CN.get(s)
    return None


def _period_adj(s, h):
    """按时段词修正小时：下午/晚上 +12，中午 1~5 点视为下午。"""
    if re.search(r"下午|晚上|傍晚|夜里|今晚", s) and h < 12:
        return h + 12
    if "中午" in s and 1 <= h <= 5:
        return h + 12
    return h


def _extract_time(s):
    """从文本提取 (时, 分)，无则 None。支持 8:30 / 八点 / 八点半 / 九点一刻。"""
    m = re.search(r"(\d{1,2})[:：](\d{2})", s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        h = _period_adj(s, h)
        if 0 <= h < 24 and 0 <= mi < 60:
            return h, mi
        return None
    m = re.search(
        r"([" + _NUM_CHARS + r"]+)\s*点\s*"
        r"(半|一刻|三刻|([" + _NUM_CHARS + r"]+)\s*分?)?", s)
    if not m:
        return None
    h = _num(m.group(1))
    if h is None:
        return None
    mi = 0
    tail = m.group(2)
    if tail == "半":
        mi = 30
    elif tail == "一刻":
        mi = 15
    elif tail == "三刻":
        mi = 45
    elif tail:
        v = _num(re.sub(r"\s*分$", "", tail))
        if v is not None:
            mi = v
    h = _period_adj(s, h)
    if 0 <= h < 24 and 0 <= mi < 60:
        return h, mi
    return None


def parse_when(text):
    """解析时间描述。返回 (expr, 人类可读说明)；失败返回 (None, 原因)。"""
    s = (text or "").strip()
    if not s:
        return None, "时间描述为空"
    low = s.lower()

    # 标准表达式直接透传
    if _EXPR_RE.match(low):
        return low, f"标准表达式 {low}"

    now = datetime.now()

    # 每小时
    if "每小时" in s or "每个小时" in s:
        return "hourly", "每小时"

    # 每天 / 每日
    if re.search(r"每天|每日|每晚|每早", s):
        t = _extract_time(s)
        if t is None:
            return None, "识别到『每天』但没解析出时刻，试试『每天8点』"
        h, mi = t
        return (f"daily {h:02d}:{mi:02d}",
                f"每天 {h:02d}:{mi:02d}")

    # 每周X
    m = re.search(r"每周([一二三四五六日天])", s)
    if m:
        wd_cn = m.group(1)
        t = _extract_time(s)
        if t is None:
            return None, "识别到『每周X』但没解析出时刻"
        h, mi = t
        return (f"weekly {_WD[wd_cn]} {h:02d}:{mi:02d}",
                f"每周{wd_cn} {h:02d}:{mi:02d}")

    # 每 N 分钟 / 小时
    m = re.search(
        r"每\s*(半|[" + _NUM_CHARS + r"]+)\s*(分钟|分|个小时|小时|钟头)", s)
    if m:
        n_s, unit = m.group(1), m.group(2)
        n = 0.5 if n_s == "半" else _num(n_s)
        if n is None or n <= 0:
            return None, f"无法解析周期数字：{n_s}"
        if "分" in unit:
            total = int(n)          # 单位是分钟
        else:
            total = int(n * 60)     # 单位是小时/钟头
        if total < 1:
            return None, "周期太短"
        if total % 60 == 0 and total >= 60:
            return f"every {total // 60}h", f"每 {total // 60} 小时"
        return f"every {total}m", f"每 {total} 分钟"

    # N 分钟后 / 小时后
    m = re.search(
        r"(半|[" + _NUM_CHARS + r"]+)\s*(分钟|分|个小时|小时|钟头)\s*后", s)
    if m:
        n_s, unit = m.group(1), m.group(2)
        n = 0.5 if n_s == "半" else _num(n_s)
        if n is None or n <= 0:
            return None, f"无法解析时间数字：{n_s}"
        if "分" in unit:
            delta = timedelta(minutes=n)
            label = f"{int(n)} 分钟后"
        else:
            delta = timedelta(hours=n)
            label = "半小时后" if n == 0.5 else f"{n:g} 小时后"
        t = now + delta
        return (f"once {t:%Y-%m-%d %H:%M}", f"{label}（{t:%H:%M}）")

    # 明天 / 今天
    if re.search(r"明天|明日", s):
        t = _extract_time(s)
        if t is None:
            return None, "识别到『明天』但没解析出时刻"
        h, mi = t
        d = (now + timedelta(days=1)).date()
        return f"once {d} {h:02d}:{mi:02d}", f"明天 {h:02d}:{mi:02d}"

    if re.search(r"今天|今日|今晚", s):
        t = _extract_time(s)
        if t is None:
            return None, "识别到『今天』但没解析出时刻"
        h, mi = t
        cand = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if cand <= now:
            d = (now + timedelta(days=1)).date()
            return (f"once {d} {h:02d}:{mi:02d}",
                    f"该时刻已过，改为明天 {h:02d}:{mi:02d}")
        return f"once {now.date()} {h:02d}:{mi:02d}", f"今天 {h:02d}:{mi:02d}"

    # 裸时刻：今天该点未到则今天，否则明天
    t = _extract_time(s)
    if t:
        h, mi = t
        cand = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if cand <= now:
            cand += timedelta(days=1)
        return (f"once {cand:%Y-%m-%d %H:%M}",
                f"一次（{cand:%m-%d %H:%M}）")

    return None, ("没听懂时间描述。可以这样写：每天8点 / 每周一 10:00 / "
                  "一小时后 / 明天九点半 / 每小时 / 每30分钟，"
                  "或标准表达式 daily 08:00")
