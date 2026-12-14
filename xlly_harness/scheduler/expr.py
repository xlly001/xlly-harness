import re
from datetime import datetime, timedelta

WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3,
            "fri": 4, "sat": 5, "sun": 6}


def _hhmm(s):
    m = re.match(r"^(\d{1,2}):(\d{2})$", s.strip())
    if not m:
        raise ValueError(f"时间格式错误：{s}，应为 HH:MM")
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ValueError(f"时间越界：{s}")
    return h, mi


def next_run(expr, last=None):
    now = datetime.now()
    last = last or now
    e = expr.strip().lower()

    m = re.match(r"^every\s+(\d+)\s*([mh])$", e)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = timedelta(minutes=n) if unit == "m" else timedelta(hours=n)
        return last + delta

    if e == "hourly":
        return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)

    m = re.match(r"^daily\s+(\d{1,2}:\d{2})$", e)
    if m:
        h, mi = _hhmm(m.group(1))
        cand = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if cand <= now:
            cand += timedelta(days=1)
        return cand

    m = re.match(r"^weekly\s+(\w{3})\s+(\d{1,2}:\d{2})$", e)
    if m:
        wd = WEEKDAYS.get(m.group(1))
        if wd is None:
            raise ValueError(f"星期缩写错误：{m.group(1)}")
        h, mi = _hhmm(m.group(2))
        cand = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        days_ahead = (wd - now.weekday()) % 7
        if days_ahead == 0 and cand <= now:
            days_ahead = 7
        return cand + timedelta(days=days_ahead)

    m = re.match(r"^once\s+(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})$", e)
    if m:
        h, mi = _hhmm(m.group(2))
        d = datetime.strptime(m.group(1), "%Y-%m-%d")
        return d.replace(hour=h, minute=mi)

    raise ValueError(f"无法解析表达式：{expr}")


def is_once(expr):
    return expr.strip().lower().startswith("once ")
