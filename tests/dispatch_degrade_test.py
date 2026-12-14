# -*- coding: utf-8 -*-
"""协同失败降级语义回归：对端不可达必须本机单跑且**明说没协同成功**。

运行：
    python -m unittest tests.dispatch_degrade_test -v

判据：
  · 远端异常时 ``dispatch`` 仍返回 ``ok=True``（不丢活）；
  · 结果带 ``degraded=True`` / ``degraded_from`` / ``notice``；
  · ``notice`` 取自 i18n，且 zh/en 两语种都在；
  · 本地优先且远端未被尝试时不得误标降级（负向对照）；
  · 全部执行者失败时如实返回失败，不把降级说成成功。
"""
import os
import sys
import tempfile
import unittest

# [2026-11-09] 强制赋值而非 setdefault：共享根下 setdefault 不覆盖，
# 会把派发状态写进共享根/真实根；且实参先求值会白建孤儿目录。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-dispatch-")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import i18n                                  # noqa: E402
from xlly_harness.core import dispatch as D                    # noqa: E402


def unreachable(peer, prompt, **kwargs):
    """模拟对端 ssh/HTTP 不可达。"""
    raise ConnectionRefusedError("对端 %s 拒绝连接" % (peer or {}).get("name"))


def failing_peer(peer, prompt, **kwargs):
    return {"ok": False, "error": "对端执行失败", "reply": {}}


class DispatchDegradeTestCase(unittest.TestCase):

    def setUp(self):
        # 幂等租约是进程级全局表，用例之间必须清干净。
        D._LEASES.clear()

    def build_peer(self, name="peer-x", delegate=unreachable):
        return D.PeerWorker({"name": name, "host": "10.0.0.9"},
                            delegate=delegate, name=name)

    def test_unreachable_peer_falls_back_to_local_with_notice(self):
        ran = []
        local = D.LocalWorker(lambda prompt, ctx: ran.append(prompt) or "local-ok")
        peer = self.build_peer()
        res = D.dispatch({"idx": 0, "task": "do-it", "task_id": "T-1"},
                         workers=[peer], ctx={"trace_id": "tr-1"}, local=local)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["worker"], "local")
        self.assertEqual(ran, ["do-it"])
        self.assertTrue(res.get("degraded"), "远端失联却没标降级")
        self.assertEqual(res.get("degraded_from"), ["peer-x"])
        self.assertEqual(res.get("notice"),
                         i18n.t("dispatch.degraded_local", peers="peer-x"))

    def test_dispatch_many_marks_each_degraded_slot(self):
        ran = []
        local = D.LocalWorker(lambda prompt, ctx: ran.append(prompt) or "ok:" + prompt)
        peers = [self.build_peer("peer-x")]
        steps = [{"idx": 0, "task": "a", "task_id": "A"},
                 {"idx": 1, "task": "b", "task_id": "B"}]
        results = D.dispatch_many(steps, workers=peers, ctx={"trace_id": "tr-2"},
                                  local=local, max_parallel=2)
        self.assertEqual(len(results), 2)
        # 远端槽位（a）失联 -> 本地兜底：必须标降级。
        self.assertTrue(results[0].get("ok"), results[0])
        self.assertTrue(results[0].get("degraded"), results[0])
        self.assertEqual(results[0].get("degraded_from"), ["peer-x"])
        # 本地槽位（b）本来就归本地，不算降级，不得误标。
        self.assertTrue(results[1].get("ok"), results[1])
        self.assertNotIn("degraded", results[1])
        self.assertEqual(sorted(ran), ["a", "b"])

    def test_local_first_does_not_claim_degradation(self):
        local = D.LocalWorker(lambda prompt, ctx: "local-ok")
        peer = self.build_peer()
        res = D.dispatch({"idx": 0, "task": "x", "task_id": "T-2"},
                         workers=[peer], ctx={}, local=local,
                         prefer_remote=False)
        self.assertTrue(res["ok"])
        self.assertNotIn("degraded", res,
                         "本地先成功且未尝试远端时不得误标降级")

    def test_all_fail_reports_failure_not_degraded_success(self):
        local = D.LocalWorker(lambda prompt, ctx: "[失败] 本机也炸了")
        peer = self.build_peer("peer-y", delegate=failing_peer)
        res = D.dispatch({"idx": 0, "task": "x", "task_id": "T-3"},
                         workers=[peer], ctx={}, local=local)
        self.assertFalse(res["ok"])
        self.assertNotEqual(res.get("worker"), "")
        self.assertEqual(res.get("degraded_from"), ["peer-y"])
        self.assertNotIn("degraded", res)

    def test_degraded_notice_i18n_covers_all_preset_langs(self):
        # [R136.66] 预设语种从 zh/en 扩到 10 个；懒加载语种要先加载再断言。
        self.assertTrue({"zh", "en"} <= set(i18n.LANGS), i18n.LANGS)
        i18n.load_all_languages()
        for key in ("dispatch.degraded_local", "dispatch.degraded_short"):
            entry = i18n._MESSAGES[key]
            for lang in i18n.LANGS:
                self.assertTrue(entry.get(lang), "%s 缺 %s 语种" % (key, lang))


if __name__ == "__main__":
    unittest.main(verbosity=2)
