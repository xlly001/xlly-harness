# -*- coding: utf-8 -*-
"""tests/cost_meter_test.py — 实时花费仪表（R136.101 / 2026-11-10）。

钉住四条本模块存在的理由：
  1. **「未测」≠「0」**：未知单价渲染「未测」，免费单价渲染 $0.0000；
     未知花费渲染「未测」，已测零花费渲染 $0.0000；
  2. **额度 0 = 不限**：出现「不限」且绝不出现「已用尽」；额度耗尽时反之；
  3. 预计耗尽：无速度 → 未测；速度 0 → 不会耗尽；有速度 → 数值可复算；
  4. 版面：每行显示宽度 == width（40 / 56 / 80），上色不改变可见文字。

运行：python tests/cost_meter_test.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
# 私有数据根：不让本套件落到共享目录（用完即删，不留孤儿目录）。
_DATA = tempfile.mkdtemp(prefix="xlly-costmeter-test-")
os.environ["XLLY_DATA"] = _DATA
atexit.register(shutil.rmtree, _DATA, True)

from xlly_harness.cli.widths import dw, plain  # noqa: E402
from xlly_harness.cli.panels.cost_meter import (  # noqa: E402
    I18N_KEYS,
    STATE_EXHAUSTED,
    STATE_NO_BURN,
    STATE_OK,
    STATE_UNLIMITED,
    STATE_UNMEASURED,
    CostSnapshot,
    build_snapshot,
    burn_rate,
    eta_hours,
    eta_state,
    quota_state,
    render_gauge,
    render_panel,
    render_panel_colored,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── 词条桩：译文本体由调用方合并，测试只看语义，不依赖语种文件 ──
ZH = {
    "costmeter.title": "花费仪表",
    "costmeter.label.spent_today": "今日已花",
    "costmeter.label.remaining": "剩余额度",
    "costmeter.label.usage": "额度占用",
    "costmeter.label.burn": "当前速度",
    "costmeter.label.eta": "预计耗尽",
    "costmeter.label.price_header": "单价（{unit}）",
    "costmeter.label.price_hit": "缓存命中",
    "costmeter.label.price_miss": "缓存未命中",
    "costmeter.label.price_out": "输出",
    "costmeter.label.pricing": "计价口径",
    "costmeter.value.unmeasured": "未测",
    "costmeter.value.unlimited": "不限",
    "costmeter.value.exhausted": "已用尽",
    "costmeter.value.exhausted_over": "已用尽 · 超出 {over}",
    "costmeter.value.no_burn": "不会耗尽（速度为 0）",
    "costmeter.value.eta_not_applicable": "不适用（额度不限）",
    "costmeter.value.remaining_of": "{left} / {total}",
    "costmeter.value.percent": "{pct}%",
    "costmeter.value.per_hour": "{amount}/h",
    "costmeter.eta.minutes": "{m} 分钟",
    "costmeter.eta.hours_minutes": "{h} 小时 {m} 分",
    "costmeter.eta.days_hours": "{d} 天 {h} 小时",
    "costmeter.tier.exact": "精确单价",
    "costmeter.tier.approx": "同厂近似（{model} 按 flash 档）",
    "costmeter.tier.free": "免费（单价为 0）",
    "costmeter.tier.unknown": "未收录型号，单价未测",
    "costmeter.price.unit": "USD / 1M tokens",
    "costmeter.note.unmeasured": "未测 = 无数据，不等于 0",
    "costmeter.note.unlimited": "额度 0 表示不限，不是余额耗尽",
    "costmeter.hint.close": "Esc 关闭",
}


def tr(key, **kw):
    return ZH[key].format(**kw)


def text_of(snap, width=56):
    return "\n".join(render_panel(snap, width=width, tr=tr))


def row_of(snap, label, width=56):
    for line in render_panel(snap, width=width, tr=tr):
        if label in line:
            return line
    return ""


FULL = CostSnapshot(spent_today=0.25, daily_limit=1.0, burn_per_hour=0.05,
                    price_hit=0.00282, price_miss=0.1408, price_out=0.5634,
                    model="deepseek-flash", tier="exact", priced=True)


def main():
    print("[*] 花费仪表：未测/0、不限/耗尽、预计耗尽、版面")

    # 1. 未测 vs 0（单价维度）
    unknown = CostSnapshot(spent_today=0.0, daily_limit=1.0, burn_per_hour=0.1,
                           model="mystery", tier="unknown")
    out = text_of(unknown)
    check("未知单价三个维度都占位为「未测」",
          out.count("未测") >= 4,
          "未测 出现 %d 次" % out.count("未测"))
    price_rows = [row_of(unknown, x) for x in ("缓存命中", "缓存未命中", "输出")]
    check("未知单价行不渲染成 $0.0000",
          all("$0.0000" not in x and "未测" in x for x in price_rows),
          price_rows)

    free = CostSnapshot(spent_today=0.0, daily_limit=1.0, burn_per_hour=0.1,
                        price_hit=0.0, price_miss=0.0, price_out=0.0,
                        model="ollama", tier="free", priced=False)
    out = text_of(free)
    hit = row_of(free, "缓存命中")
    check("免费单价是测到的 0（$0.0000）", "$0.0000" in hit, hit)
    check("免费单价不冒充「未测」", "未测" not in hit, hit)

    # 2. 未测 vs 0（花费维度）
    no_spend = CostSnapshot(spent_today=None, daily_limit=1.0)
    zero_spend = CostSnapshot(spent_today=0.0, daily_limit=1.0)
    a, b = row_of(no_spend, "今日已花"), row_of(zero_spend, "今日已花")
    check("花费未测 -> 未测", "未测" in a and "$0.0000" not in a, a)
    check("花费 0 -> $0.0000", "$0.0000" in b, b)

    # 3. 额度 0 = 不限，不是耗尽
    unlimited = CostSnapshot(spent_today=3.0, daily_limit=0.0,
                             burn_per_hour=0.1, model="x", tier="unknown")
    out = text_of(unlimited)
    check("额度 0 判定为不限", quota_state(unlimited) == STATE_UNLIMITED,
          quota_state(unlimited))
    check("额度 0 渲染「不限」", "不限" in out, row_of(unlimited, "剩余额度"))
    check("额度 0 绝不渲染「已用尽」", "已用尽" not in out, out)
    check("额度 0 有专门说明", "不是余额耗尽" in out)
    check("额度 0 的额度条是文字占位",
          "不限" in render_gauge(unlimited, tr=tr),
          render_gauge(unlimited, tr=tr))

    # 4. 真正耗尽：limit > 0 且 spent >= limit
    over = CostSnapshot(spent_today=1.2, daily_limit=1.0, burn_per_hour=0.3,
                        price_hit=1.0, price_miss=1.0, price_out=1.0,
                        model="x", tier="exact", priced=True)
    out = text_of(over)
    check("超出额度判定为已用尽", quota_state(over) == STATE_EXHAUSTED)
    check("耗尽渲染「已用尽」", "已用尽" in out, row_of(over, "剩余额度"))
    check("耗尽给出超出金额", "超出 $0.2000" in out, row_of(over, "剩余额度"))
    check("耗尽不出现「不限」", "不限" not in out)

    # 5. 预计耗尽三态
    check("无速度 -> 未测", eta_state(zero_spend) == STATE_UNMEASURED,
          eta_state(zero_spend))
    check("无速度行显示未测", "未测" in row_of(zero_spend, "预计耗尽"))
    still = CostSnapshot(spent_today=0.1, daily_limit=1.0, burn_per_hour=0.0)
    check("速度 0 -> 不会耗尽", eta_state(still) == STATE_NO_BURN)
    check("速度 0 行显示不会耗尽",
          "不会耗尽" in row_of(still, "预计耗尽"))
    check("正常态 eta 可复算", eta_state(FULL) == STATE_OK
          and abs(eta_hours(FULL) - 15.0) < 1e-9, eta_hours(FULL))
    check("正常态渲染 15 小时 0 分",
          "15 小时 0 分" in row_of(FULL, "预计耗尽"),
          row_of(FULL, "预计耗尽"))
    half = CostSnapshot(spent_today=0.9, daily_limit=1.0, burn_per_hour=0.4)
    check("半小时内可复算且按分钟四舍五入",
          "15 分钟" in row_of(half, "预计耗尽"),
          row_of(half, "预计耗尽"))

    # 6. 速度采样：少于两点/回滚 -> 未测
    check("单点不可估速度", burn_rate([(0, 0.0)]) is None)
    check("账本回滚不可估速度",
          burn_rate([(0, 1.0), (3600, 0.5)]) is None)
    check("两点估速 = 1.0/h",
          abs((burn_rate([(0, 0.0), (3600, 1.0)]) or 0.0) - 1.0) < 1e-9,
          burn_rate([(0, 0.0), (3600, 1.0)]))

    # 7. 版面：每行显示宽度严格等于 width
    bad = []
    for width in (40, 56, 80):
        for line in render_panel(FULL, width=width, tr=tr):
            if dw(line) != width:
                bad.append((width, dw(line), line))
    check("三档宽度的每行宽度都精确", not bad, bad[:3])

    # 8. 上色不改变可见文字
    same = True
    for width in (40, 56):
        same = same and ([plain(x) for x in
                          render_panel_colored(FULL, width=width, tr=tr)]
                         == render_panel(FULL, width=width, tr=tr))
    check("colored 与 plain 可见文字一致", same)

    # 9. 词条清单：唯一、前缀正确、渲染器用到的 key 都在清单里
    check("词条 key 无重复", len(I18N_KEYS) == len(set(I18N_KEYS)),
          len(I18N_KEYS))
    check("词条 key 全部以 costmeter. 开头",
          all(k.startswith("costmeter.") for k in I18N_KEYS))
    check("词条桩覆盖模块声明的全部 key",
          set(I18N_KEYS) <= set(ZH),
          sorted(set(I18N_KEYS) - set(ZH)))

    # 10. 接线：build_snapshot 与 cost 模块同源，unknown 不补 0
    snap = build_snapshot({"budget": {"daily_usd": 0}}, model="mystery-model")
    check("build_snapshot: daily_usd=0 是「不限」",
          quota_state(snap) == STATE_UNLIMITED, snap.daily_limit)
    check("build_snapshot: 未知型号单价为 None（未测）",
          snap.price_hit is None and snap.price_miss is None
          and snap.price_out is None,
          (snap.price_hit, snap.price_miss, snap.price_out))
    check("build_snapshot: 已知型号单价非 None",
          build_snapshot({}, model="deepseek-flash").price_out is not None)
    check("build_snapshot: 今日花费有真实读数（缺账本=0.0）",
          build_snapshot({}).spent_today == 0.0,
          build_snapshot({}).spent_today)

    print()
    if FAILS:
        print("[!!] %d 项失败：%s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
