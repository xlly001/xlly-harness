# -*- coding: utf-8 -*-
"""capability_negotiation 回归：探不到必须是 None + 三态协商 + 未知项影响面。

运行：
    python -m unittest tests.capability_negotiation_test -v
    python tests/capability_negotiation_test.py

覆盖：
  · 五个探测项在「探不到」时一律返回 None，不返回 0 / False / 80，也不抛错；
  · 0 与 None 是两件事：声明的 ``disk_free: 0`` 保留 0（真的没余量），
    缺字段才是 None；
  · 协商三态 ``accept`` / ``reject`` / ``accept_degraded`` 各自带理由；
  · 探不到且非硬性 → 降级；探不到且硬性 → 拒绝；已知不够 → 拒绝；
  · 探不到的项永远不计入「具备」，即使结论是 accept；
  · ``explain_unknown`` 逐项给出对结论的影响等级；
  · 声明的前向兼容（未知字段进 extra、脏类型收敛成 None、不抛错）。

纯离线：不联网（网络探测全部注入 connector）、不写真实 data/。
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

# 数据根隔离 + 固定中文文案，避免机器上的 config.toml 影响断言。
_TMP = tempfile.mkdtemp(prefix="xlly-capneg-")
atexit.register(shutil.rmtree, _TMP, True)
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _testpath import ROOT  # noqa: E402,F401
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import capability_negotiation as CN  # noqa: E402

GIB = 1024 ** 3


class _FakeStream:
    """假终端流：只实现 probe_term_width 需要的两个方法。"""

    def __init__(self, tty, fd=0):
        self._tty = tty
        self._fd = fd

    def isatty(self):
        return self._tty

    def fileno(self):
        return self._fd


def _full_cap(**kw):
    """一台五项全测到的设备。"""
    base = dict(cpu_cores=8, mem_available=2 * GIB, disk_free=10 * GIB,
                network=True, term_width=120)
    base.update(kw)
    return CN.LocalCapability(**base)


class ProbeNoneTest(unittest.TestCase):
    """探测：探不到 = None，且绝不抛错。"""

    def test_01_cpu_none_stays_none(self):
        with mock.patch.object(CN.os, "cpu_count", return_value=None):
            self.assertIsNone(CN.probe_cpu_cores())

    def test_02_cpu_zero_is_not_a_reading(self):
        # 0 核没有物理意义：要么探不到，要么读数坏了，不能当「0 核设备」。
        with mock.patch.object(CN.os, "cpu_count", return_value=0):
            self.assertIsNone(CN.probe_cpu_cores())

    def test_03_cpu_normal(self):
        with mock.patch.object(CN.os, "cpu_count", return_value=12):
            self.assertEqual(CN.probe_cpu_cores(), 12)

    def test_04_cpu_probe_raising_is_none(self):
        with mock.patch.object(CN.os, "cpu_count", side_effect=RuntimeError("boom")):
            self.assertIsNone(CN.probe_cpu_cores())

    def _meminfo(self, text):
        fd, path = tempfile.mkstemp(prefix="meminfo-", dir=_TMP)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_05_mem_available_parsed(self):
        path = self._meminfo("MemTotal: 8000000 kB\nMemAvailable:   1048576 kB\n")
        self.assertEqual(CN.probe_mem_available(path), 1048576 * 1024)

    def test_06_mem_missing_file_is_none(self):
        self.assertIsNone(CN.probe_mem_available(os.path.join(_TMP, "no-such-meminfo")))

    def test_07_mem_without_field_is_none(self):
        path = self._meminfo("MemTotal: 8000000 kB\n")
        self.assertIsNone(CN.probe_mem_available(path))

    def test_08_mem_zero_kb_is_none(self):
        # MemAvailable: 0 只会出现在读坏/被裁剪的 /proc 上，不能当「内存耗尽」。
        path = self._meminfo("MemAvailable: 0 kB\n")
        self.assertIsNone(CN.probe_mem_available(path))

    def test_09_disk_missing_path_is_none(self):
        self.assertIsNone(CN.probe_disk_free(os.path.join(_TMP, "no-such-dir")))

    def test_10_disk_real_path_returns_int(self):
        value = CN.probe_disk_free(_TMP)
        self.assertIsNotNone(value)
        self.assertIsInstance(value, int)
        self.assertGreaterEqual(value, 0)

    def test_11_network_without_target_is_not_probed(self):
        # 没给目标 = 没测，不是「测了不通」。
        self.assertIsNone(CN.probe_network())

    def test_12_network_connector_true_false_none(self):
        self.assertTrue(CN.probe_network(("127.0.0.1", 9),
                                         connector=lambda h, p, t: True))
        self.assertFalse(CN.probe_network(("127.0.0.1", 9),
                                          connector=lambda h, p, t: False))
        self.assertIsNone(CN.probe_network(("127.0.0.1", 9),
                                           connector=lambda h, p, t: None))

    def test_13_network_oserror_false_other_none(self):
        def refused(host, port, timeout):
            raise OSError("refused")

        def weird(host, port, timeout):
            raise RuntimeError("weird")

        self.assertFalse(CN.probe_network(("127.0.0.1", 9), connector=refused))
        self.assertIsNone(CN.probe_network(("127.0.0.1", 9), connector=weird))

    def test_14_network_bad_target_is_none(self):
        for bad in ("1.1.1.1", ("", 443), ("h", 0), ("h", "abc"), 42):
            self.assertIsNone(CN.probe_network(bad), repr(bad))

    def test_15_term_width_non_tty_is_none(self):
        # 管道/重定向/CI 一律 None，不拿 shutil 的 80 冒充。
        self.assertIsNone(CN.probe_term_width(_FakeStream(False)))

    def test_16_term_width_stream_without_isatty_is_none(self):
        self.assertIsNone(CN.probe_term_width(object()))

    def test_17_term_width_tty_uses_real_handle(self):
        fake = _FakeStream(True, fd=7)
        with mock.patch.object(CN.os, "get_terminal_size",
                               return_value=types.SimpleNamespace(columns=132, lines=40)) as got:
            self.assertEqual(CN.probe_term_width(fake), 132)
        got.assert_called_once_with(7)

    def test_18_term_width_tty_but_zero_columns_is_none(self):
        fake = _FakeStream(True, fd=7)
        with mock.patch.object(CN.os, "get_terminal_size",
                               return_value=types.SimpleNamespace(columns=0, lines=0)):
            self.assertIsNone(CN.probe_term_width(fake))

    def test_19_term_width_default_never_fakes_80(self):
        # 默认流：真 TTY 才有值；否则 None。任何情况下都不该凭空出现正数宽度。
        value = CN.probe_term_width()
        self.assertTrue(value is None or (isinstance(value, int) and value > 0))


class DeclarationTest(unittest.TestCase):
    """声明：None 与 0 分开，脏数据收敛成 None，未知字段不丢。"""

    def test_01_zero_disk_free_is_kept(self):
        cap = CN.LocalCapability(disk_free=0)
        self.assertEqual(cap.disk_free, 0)
        self.assertNotIn(CN.ITEM_DISK_FREE, cap.unknown_items())

    def test_02_zero_cpu_cores_is_unknown(self):
        cap = CN.LocalCapability(cpu_cores=0)
        self.assertIsNone(cap.cpu_cores)
        self.assertIn(CN.ITEM_CPU_CORES, cap.unknown_items())

    def test_03_unknown_items_order_is_fixed(self):
        cap = CN.LocalCapability(cpu_cores=4)
        self.assertEqual(cap.unknown_items(), (
            CN.ITEM_MEM_AVAILABLE, CN.ITEM_DISK_FREE,
            CN.ITEM_NETWORK, CN.ITEM_TERM_WIDTH))

    def test_04_from_dict_tolerant(self):
        cap = CN.LocalCapability.from_dict({
            "cpu_cores": "8", "mem_available": "2048", "disk_free": -1,
            "network": "yes", "term_width": "abc"})
        self.assertEqual(cap.cpu_cores, 8)
        self.assertEqual(cap.mem_available, 2048)
        self.assertIsNone(cap.disk_free)      # 负数不是合法余量
        self.assertIs(cap.network, True)
        self.assertIsNone(cap.term_width)     # 脏值 = 不知道，不是 0

    def test_05_from_dict_none_is_all_unknown(self):
        cap = CN.LocalCapability.from_dict(None)
        self.assertEqual(cap.unknown_items(), CN.PROBE_ITEMS)

    def test_06_unknown_network_word_stays_none(self):
        self.assertIsNone(CN.LocalCapability.from_dict({"network": "maybe"}).network)

    def test_07_extra_roundtrip(self):
        cap = CN.LocalCapability.from_dict({"cpu_cores": 2, "future_field": [1, 2]})
        self.assertEqual(cap.extra.get("future_field"), [1, 2])
        self.assertEqual(cap.to_dict().get("future_field"), [1, 2])

    def test_08_to_dict_json_safe(self):
        raw = _full_cap().to_dict()
        json.dumps(raw)
        self.assertEqual(raw["unknown"], [])
        self.assertEqual(raw["schema_version"], CN.CAPABILITY_SCHEMA_VERSION)

    def test_09_missing_field_vs_declared_zero(self):
        absent = CN.LocalCapability.from_dict({"cpu_cores": 4})
        declared = CN.LocalCapability.from_dict({"cpu_cores": 4, "disk_free": 0})
        self.assertIsNone(absent.disk_free)
        self.assertEqual(declared.disk_free, 0)
        self.assertIn(CN.ITEM_DISK_FREE, absent.unknown_items())
        self.assertNotIn(CN.ITEM_DISK_FREE, declared.unknown_items())

    def test_10_requirement_normalizes_strict_items(self):
        req = CN.Requirement(strict_items=("term_width", "network", "bogus", "network"))
        self.assertEqual(req.strict_items, (CN.ITEM_NETWORK, CN.ITEM_TERM_WIDTH))

    def test_11_requirement_from_dict_tolerant(self):
        req = CN.Requirement.from_dict({"min_cpu_cores": "16", "strict_items": "cpu_cores"})
        self.assertEqual(req.min_cpu_cores, 16)
        self.assertEqual(req.strict_items, (CN.ITEM_CPU_CORES,))
        self.assertEqual(CN.Requirement.from_dict("nonsense").strict_items, ())


class NegotiateTest(unittest.TestCase):
    """协商：三态 + 理由字段 + 未知项不当作具备。"""

    def test_01_accept_when_all_met(self):
        res = CN.negotiate(_full_cap(), CN.Requirement(
            min_cpu_cores=4, min_mem_available=GIB, min_disk_free=GIB,
            needs_network=True, min_term_width=80))
        self.assertEqual(res.verdict, CN.VERDICT_ACCEPT)
        self.assertTrue(res.accepted())
        self.assertFalse(res.degraded())
        self.assertIn("能力满足", res.reason)
        self.assertEqual(res.blocking, ())
        self.assertEqual(res.degraded_by, ())

    def test_02_reject_when_known_insufficient(self):
        res = CN.negotiate(_full_cap(cpu_cores=2), CN.Requirement(min_cpu_cores=16))
        self.assertEqual(res.verdict, CN.VERDICT_REJECT)
        self.assertFalse(res.accepted())
        self.assertEqual(res.blocking, (CN.ITEM_CPU_CORES,))
        self.assertIn("不能接", res.reason)
        self.assertIn("CPU 核数", res.reason)

    def test_03_reject_when_unknown_and_strict(self):
        cap = _full_cap(cpu_cores=None)
        res = CN.negotiate(cap, CN.Requirement(
            min_cpu_cores=4, strict_items=(CN.ITEM_CPU_CORES,)))
        self.assertEqual(res.verdict, CN.VERDICT_REJECT)
        self.assertIn(CN.ITEM_CPU_CORES, res.blocking)
        self.assertIn("硬性要求", res.reason)
        # 探不到的项绝不能出现在「达标」里。
        self.assertNotEqual(res.item(CN.ITEM_CPU_CORES).state, CN.STATE_MET)

    def test_04_accept_degraded_when_unknown_and_soft(self):
        cap = _full_cap(cpu_cores=None)
        res = CN.negotiate(cap, CN.Requirement(min_cpu_cores=4))
        self.assertEqual(res.verdict, CN.VERDICT_ACCEPT_DEGRADED)
        self.assertTrue(res.accepted())
        self.assertTrue(res.degraded())
        self.assertEqual(res.degraded_by, (CN.ITEM_CPU_CORES,))
        self.assertIn("降级", res.reason)
        self.assertIn(CN.ITEM_CPU_CORES, res.unknown)

    def test_05_unknown_never_counted_as_met(self):
        res = CN.negotiate(CN.LocalCapability(), CN.Requirement(
            min_cpu_cores=4, min_mem_available=GIB, min_disk_free=GIB,
            needs_network=True, min_term_width=80))
        self.assertEqual(res.verdict, CN.VERDICT_ACCEPT_DEGRADED)
        for one in res.items:
            self.assertNotEqual(one.state, CN.STATE_MET, one.item)
            self.assertEqual(one.state, CN.STATE_UNKNOWN, one.item)

    def test_06_network_unreachable_rejects(self):
        res = CN.negotiate(_full_cap(network=False), CN.Requirement(needs_network=True))
        self.assertEqual(res.verdict, CN.VERDICT_REJECT)
        self.assertIn("不可达", res.reason)

    def test_07_network_unknown_degrades(self):
        res = CN.negotiate(_full_cap(network=None), CN.Requirement(needs_network=True))
        self.assertEqual(res.verdict, CN.VERDICT_ACCEPT_DEGRADED)
        self.assertEqual(res.degraded_by, (CN.ITEM_NETWORK,))

    def test_08_network_not_needed_is_not_judged(self):
        # needs_network=False 只是「不需要」，不是「必须没有网络」。
        res = CN.negotiate(_full_cap(network=False), CN.Requirement(needs_network=False))
        self.assertEqual(res.verdict, CN.VERDICT_ACCEPT)
        self.assertEqual(res.item(CN.ITEM_NETWORK).state, CN.STATE_NOT_REQUIRED)

    def test_09_not_required_unknown_affects_nothing(self):
        cap = _full_cap(term_width=None)
        res = CN.negotiate(cap, CN.Requirement(min_cpu_cores=4))
        self.assertEqual(res.verdict, CN.VERDICT_ACCEPT)
        self.assertEqual(res.item(CN.ITEM_TERM_WIDTH).impact, CN.IMPACT_NONE)
        self.assertIn(CN.ITEM_TERM_WIDTH, res.unknown)   # 仍如实列出

    def test_10_empty_requirement_accepts(self):
        res = CN.negotiate(CN.LocalCapability())
        self.assertEqual(res.verdict, CN.VERDICT_ACCEPT)
        self.assertEqual(res.reason_key,
                         "core.capability_negotiation.reason.accept_any")
        self.assertTrue(res.reason)

    def test_11_declared_zero_disk_free_rejects(self):
        cap = _full_cap(disk_free=0)
        res = CN.negotiate(cap, CN.Requirement(min_disk_free=GIB))
        self.assertEqual(res.verdict, CN.VERDICT_REJECT)
        self.assertEqual(res.blocking, (CN.ITEM_DISK_FREE,))

    def test_12_peer_json_input_is_accepted(self):
        # 对端传过来的是 JSON 字典，不是 dataclass：协商必须吃得下。
        res = CN.negotiate({"cpu_cores": 4, "disk_free": 0},
                           {"min_cpu_cores": 2, "min_disk_free": GIB})
        self.assertEqual(res.verdict, CN.VERDICT_REJECT)

    def test_13_result_to_dict_json_safe(self):
        raw = CN.negotiate(_full_cap(), CN.Requirement(min_cpu_cores=4)).to_dict()
        json.dumps(raw)
        self.assertEqual(raw["verdict"], CN.VERDICT_ACCEPT)
        self.assertEqual(len(raw["items"]), len(CN.PROBE_ITEMS))

    def test_14_precedence_reject_over_degrade(self):
        # 一项已知不够 + 一项探不到：结论必须是 reject，不是 degraded。
        cap = _full_cap(cpu_cores=1, term_width=None)
        res = CN.negotiate(cap, CN.Requirement(min_cpu_cores=4, min_term_width=80))
        self.assertEqual(res.verdict, CN.VERDICT_REJECT)
        self.assertEqual(res.blocking, (CN.ITEM_CPU_CORES,))
        self.assertEqual(res.degraded_by, (CN.ITEM_TERM_WIDTH,))


class ExplainUnknownTest(unittest.TestCase):
    """需求 4：探测不到的项单独列出，并说明对结论的影响。"""

    def test_01_only_unknown_items_listed(self):
        cap = _full_cap(cpu_cores=None)
        items = CN.explain_unknown(cap, CN.Requirement(min_cpu_cores=4))
        self.assertEqual([one.item for one in items], [CN.ITEM_CPU_CORES])
        self.assertEqual(items[0].impact, CN.IMPACT_DEGRADE)
        self.assertIn("CPU 核数", items[0].text)

    def test_02_impact_matches_verdict(self):
        cap = _full_cap(cpu_cores=None)
        res = CN.negotiate(cap, CN.Requirement(
            min_cpu_cores=4, strict_items=(CN.ITEM_CPU_CORES,)))
        items = CN.explain_unknown(cap, CN.Requirement(
            min_cpu_cores=4, strict_items=(CN.ITEM_CPU_CORES,)))
        self.assertEqual(res.verdict, CN.VERDICT_REJECT)
        self.assertEqual(items[0].impact, CN.IMPACT_BLOCKING)
        self.assertIn("拒绝", items[0].text)

    def test_03_without_requirement_impact_is_none(self):
        items = CN.explain_unknown(CN.LocalCapability())
        self.assertEqual(len(items), len(CN.PROBE_ITEMS))
        for one in items:
            self.assertEqual(one.impact, CN.IMPACT_NONE)
            self.assertIn("不影响", one.text)

    def test_04_nothing_unknown_returns_empty(self):
        self.assertEqual(CN.explain_unknown(_full_cap()), ())


class ProbeLocalCapabilityTest(unittest.TestCase):
    """组装：注入探针、异常降级、默认不联网。"""

    def test_01_injected_probes_build_capability(self):
        cap = CN.probe_local_capability(
            platform_key="termux",
            probes={
                CN.ITEM_CPU_CORES: lambda: 4,
                CN.ITEM_MEM_AVAILABLE: lambda: None,
                CN.ITEM_DISK_FREE: lambda: 0,
                CN.ITEM_NETWORK: lambda: None,
                CN.ITEM_TERM_WIDTH: lambda: None,
            })
        self.assertEqual(cap.cpu_cores, 4)
        self.assertIsNone(cap.mem_available)
        self.assertEqual(cap.disk_free, 0)
        self.assertEqual(cap.platform, "termux")
        self.assertEqual(cap.unknown_items(), (
            CN.ITEM_MEM_AVAILABLE, CN.ITEM_NETWORK, CN.ITEM_TERM_WIDTH))

    def test_02_raising_probe_becomes_none_with_note(self):
        def boom():
            raise OSError("permission denied")

        cap = CN.probe_local_capability(
            probes={CN.ITEM_CPU_CORES: boom},
            network_target=None,
        )
        self.assertIsNone(cap.cpu_cores)
        self.assertIn("probe raised OSError", cap.notes.get(CN.ITEM_CPU_CORES, ""))

    def test_03_unknown_probe_name_is_ignored(self):
        cap = CN.probe_local_capability(probes={"not_an_item": lambda: 999})
        self.assertFalse(hasattr(cap, "not_an_item"))
        self.assertNotIn("not_an_item", cap.extra)

    def test_04_default_network_is_not_probed(self):
        cap = CN.probe_local_capability(platform_key="linux")
        self.assertIsNone(cap.network)

    def test_05_notes_marked_for_undetectable(self):
        cap = CN.probe_local_capability(
            probes={CN.ITEM_MEM_AVAILABLE: lambda: None}, platform_key="win")
        self.assertEqual(cap.notes.get(CN.ITEM_MEM_AVAILABLE), "not_detectable")


if __name__ == "__main__":
    unittest.main(verbosity=2)
