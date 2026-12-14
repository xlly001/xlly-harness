"""L2 回归：回归任务「待取结论」必须进回合收尾，且只提醒一次。

背景：`_regression_check` 只投递后台 job 就返回，结论要另行 `job_status` 取。
不记账的话，回合结束时用户看到的是「改动已保存」，而回归结果永远回不到这一轮。
双向都要验：

  · 投递了但没取结论 → 回合收尾必须多一条提示（含 job_id）；
  · 取完即清 → 第二次收尾必须**不**再出现（防止每轮重复刷同一条）；
  · 提示只进返回串，**不进 history**（`STATE["_history"]` 不被污染）。
"""
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.agent import loop as L                             # noqa: E402
from xlly_harness.i18n import LANGS, _MESSAGES, t, load_all_languages  # noqa: E402
from xlly_harness.state import STATE                                 # noqa: E402
from xlly_harness.tools import self_upgrade as SU                    # noqa: E402

KEY = "self_upgrade.pending_verify"


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0


def _render(job_id):
    return t(KEY, job_id=job_id)


def t_i18n():
    print("\n[1] 多语言：pending_verify 10 语齐全且占位符一致")
    load_all_languages()
    item = _MESSAGES.get(KEY) or {}
    missing = [lang for lang in LANGS if not item.get(lang)]
    check("10 语种无缺项", not missing, missing)
    bad = [lang for lang in LANGS if "{job_id}" not in (item.get(lang) or "")]
    check("每个语种都带 {job_id} 占位符", not bad, bad)
    check("渲染结果替换了占位符", "job-9" in _render("job-9"), _render("job-9"))


def t_hint_once():
    print("\n[2] 有 job → 收尾带提示；取完即清（第二次不再出现）")
    STATE.pop("pending_verify", None)
    STATE["pending_verify"] = [{"job_id": "job-42", "backup": "bk-1"}]
    out = L._append_pending_verify("改动已保存")
    check("保留原文", out.startswith("改动已保存"), out)
    check("带 i18n 渲染后的提示", _render("job-42") in out, out)
    again = L._append_pending_verify("第二段")
    check("第二次不再重复（已消费）", again == "第二段", again)


def t_no_job_passthrough():
    print("\n[3] 无 job → 原样透传（含非字符串）")
    STATE.pop("pending_verify", None)
    check("普通文本原样", L._append_pending_verify("abc") == "abc")
    check("None 原样", L._append_pending_verify(None) is None)
    check("空串不崩", L._append_pending_verify("") == "")


def t_regression_records():
    print("\n[4] 投递回归时必须登记 job 句柄（并写进返回串）")
    STATE.pop("pending_verify", None)
    old = SU._start_regression
    SU._start_regression = lambda backup_name="": ("job-77", "已投递后台回归")
    try:
        _jid, msg, ran = SU._regression_check("bk-l2")
    finally:
        SU._start_regression = old
    jobs = [j.get("job_id") for j in STATE.get("pending_verify") or []
            if isinstance(j, dict)]
    check("ran=True", ran is True, ran)
    check("STATE 里登记了 job-77", jobs == ["job-77"], jobs)
    check("返回串带 job_id", "job-77" in msg, msg)
    STATE.pop("pending_verify", None)


def t_not_in_history():
    print("\n[5] 提示不进 history（一次性提醒不是对话内容）")
    STATE.pop("pending_verify", None)
    hist = [{"role": "user", "content": "改一下"}]
    STATE["_history"] = hist
    STATE["pending_verify"] = [{"job_id": "job-88", "backup": ""}]
    L._append_pending_verify("改动已保存")
    check("history 未被追加", len(hist) == 1, hist)
    check("history 里没有该提示", "job-88" not in str(hist), hist)


def t_clear_on_new_turn():
    print("\n[6] 新回合必须清掉上一轮遗留记账（静态）")
    src = inspect.getsource(L._prepare_turn)
    check("_prepare_turn 里有 pending_verify 清理", 'pop("pending_verify"' in src, src[-300:])


if __name__ == "__main__":
    t_i18n()
    t_hint_once()
    t_no_job_passthrough()
    t_regression_records()
    t_not_in_history()
    t_clear_on_new_turn()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("回归待取结论提示双向回归全部通过")
