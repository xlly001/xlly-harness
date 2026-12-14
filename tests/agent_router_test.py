# -*- coding: utf-8 -*-
"""agent_router 回归：四维打分 + 否定范围 + 明细可解释 + 真实目录冒烟。

运行：
    python tests/agent_router_test.py
    python -m unittest tests.agent_router_test -v
    python tests/agent_router_test.py --samples      # 打印 20 条真实请求的排序样例

只读被测模块；数据根已重定向到临时目录，不写真实 data/。
"""
import atexit
import os
import shutil
import sys
import tempfile
import unittest

# 数据根隔离 + 固定中文文案，避免机器上的 config.toml / 语言设置影响断言。
_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-agent-router-")
atexit.register(shutil.rmtree, _DATA_ROOT, True)
os.environ["XLLY_DATA"] = _DATA_ROOT
os.environ["XLLY_LANG"] = "zh"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import agent_router as AR  # noqa: E402


def doc(name, description="", parameters=()):
    return AR.ToolDoc(name=name, description=description, parameters=parameters)


FILES = [
    doc("read_file", "读文件，支持 offset/limit 分段读取", ("path", "offset", "limit")),
    doc("write_file", "整份写文件，覆盖原内容", ("path", "content")),
    doc("edit_file", "替换文件里首次出现的片段", ("path", "old_text", "new_text")),
    doc("delete_file", "删除文件或目录", ("path",)),
    doc("list_dir", "列目录里的文件", ("path",)),
]


class DimensionTest(unittest.TestCase):
    """四个维度各自能被看见，且明细能对上总分。"""

    def test_01_name_hit_ranks_file_tool_first(self):
        ranked = AR.rank_tools("读取文件", FILES, k=3)
        self.assertEqual(ranked[0].name, "read_file")
        # 「读取」关键词给出 read，「文件」给出 file：两个名称部件各 1 单元 × 3.0。
        self.assertEqual(ranked[0].score.breakdown()["name"], 6.0)

    def test_02_description_hit_without_name_overlap(self):
        tools = [doc("alpha_tool", "把图片里的文字识别出来"),
                 doc("beta_tool", "查询天气")]
        ranked = AR.rank_tools("帮我识别图片文字", tools, k=2)
        self.assertEqual(ranked[0].name, "alpha_tool")
        self.assertGreater(ranked[0].score.description, 0)

    def test_03_parameter_hit_is_scored(self):
        score = AR.score_tool("按 offset 和 limit 分段读", FILES[0])
        self.assertGreater(score.parameter, 0)
        # offset / limit 两个参数名各 1 单元，乘当前参数权重。
        self.assertEqual(score.breakdown()["parameter"], 2.0 * AR.DEFAULT_WEIGHTS["parameter"])

    def test_04_breakdown_sums_to_total(self):
        for item in AR.rank_tools("帮我读取配置文件的 offset", FILES, k=5):
            b = item.score.breakdown()
            self.assertAlmostEqual(
                b["total"], b["name"] + b["description"] + b["parameter"] + b["negation"],
                places=4)
            self.assertAlmostEqual(b["total"], item.score.total, places=4)

    def test_05_description_cap_prevents_token_stuffing(self):
        # 24 个连续汉字 -> 23 个不同双字，全部命中描述；必须被 8 单元上限截断。
        phrase = "文件目录读取写入删除搜索命令截图配置日志路径内容"
        stuffed = doc("stuffed_tool", phrase)
        score = AR.score_tool(phrase, stuffed)
        self.assertEqual(score.breakdown()["description"], AR.DESCRIPTION_CAP * 1.0)
        self.assertIn("description", score.capped)


class NegationTest(unittest.TestCase):
    """否定词只压被禁止的对象，不连坐同族工具。"""

    def test_10_named_tool_after_negation_is_penalised(self):
        tools = [doc("run_shell", "跑一条命令", ("command",)),
                 doc("read_file", "读文件", ("path",))]
        ranked = AR.rank_tools("不要用 run_shell，帮我读取配置", tools, k=2)
        shell = [x for x in ranked if x.name == "run_shell"][0]
        self.assertLess(shell.score.negation, 0)
        self.assertNotEqual(ranked[0].name, "run_shell")

    def test_11_negation_does_not_punish_read_file(self):
        ranked = AR.rank_tools("不要删除文件，帮我读取配置", FILES, k=5)
        read = [x for x in ranked if x.name == "read_file"][0]
        delete = [x for x in ranked if x.name == "delete_file"][0]
        self.assertEqual(read.score.breakdown()["negation"], 0.0)
        self.assertLess(delete.score.negation, 0)
        self.assertGreater(read.score.total, delete.score.total)

    def test_12_reminder_phrase_is_exempt(self):
        score = AR.score_tool("不要忘记读取配置文件", FILES[0])
        self.assertEqual(score.breakdown()["negation"], 0.0)
        self.assertGreater(score.total, 0)

    def test_13_negation_cap(self):
        # 四个分句都点名禁止 -> 8 单元，必须被 3 单元上限截断为 -18。
        request = "不要 run_shell，不要 run_shell，不要 run_shell，不要 run_shell"
        score = AR.score_tool(request, doc("run_shell", "跑一条命令"))
        self.assertEqual(
            score.breakdown()["negation"],
            -AR.NEGATION_CAP * AR.DEFAULT_WEIGHTS["negation"])
        self.assertIn("negation", score.capped)

    def test_14_head_object_only_keeps_scope_tight(self):
        # 「不要删除文件」的头部目标是 delete，不是 file；write_file 不得被连坐。
        score = AR.score_tool("不要删除文件", FILES[1])
        self.assertEqual(score.breakdown()["negation"], 0.0)


class ShapeAndConfigTest(unittest.TestCase):
    """schema 容错、权重可配、空输入与排序确定性。"""

    def test_20_schema_shapes(self):
        wrapped = {"type": "function", "function": {
            "name": "read_file", "description": "读文件",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}
        flat = {"name": "list_dir", "description": "列目录", "parameters": ["path"]}
        self.assertEqual(AR.ToolDoc.from_schema(wrapped).parameters, ("path",))
        self.assertEqual(AR.ToolDoc.from_schema(flat).parameters, ("path",))
        self.assertEqual(AR.ToolDoc.from_schema({"name": "x", "parameters": 3}).name, "x")
        self.assertEqual(AR.ToolDoc.from_schema(None).name, "")

    def test_21_weights_are_configurable(self):
        # 名称都不含 read；默认靠描述选 zeta，描述权重归零后退化为字母序 alpha。
        tools = [doc("zeta_tool", "read files"), doc("alpha_tool", "write files")]
        default = AR.rank_tools("read", tools, k=1)[0].name
        zeroed = AR.rank_tools("read", tools, k=1, weights={"description": 0.0})[0].name
        self.assertEqual(default, "zeta_tool")
        self.assertEqual(zeroed, "alpha_tool")

    def test_22_unknown_weight_rejected(self):
        with self.assertRaises(ValueError):
            AR.ToolRouter(FILES, weights={"names": 1.0})

    def test_23_empty_inputs(self):
        self.assertEqual(AR.rank_tools("读文件", [], k=3), [])
        self.assertEqual(AR.ToolRouter(FILES).rank("读文件", k=0), [])
        ranked = AR.rank_tools("", FILES, k=2)
        self.assertEqual([x.name for x in ranked], ["delete_file", "edit_file"])

    def test_24_top_k_and_deterministic_tie_break(self):
        tools = [doc("b_tool", "无"), doc("a_tool", "无"), doc("c_tool", "无")]
        first = AR.rank_tools("完全没有命中", tools, k=2)
        second = AR.rank_tools("完全没有命中", tools, k=2)
        self.assertEqual([x.name for x in first], ["a_tool", "b_tool"])
        self.assertEqual([x.name for x in first], [x.name for x in second])
        self.assertEqual([x.rank for x in first], [1, 2])

    def test_25_explain_contains_every_dimension(self):
        text = AR.explain_ranking("读文件", AR.rank_tools("读文件", FILES, k=1))
        for label in ("名称命中", "描述命中", "参数命中", "否定惩罚"):
            self.assertIn(label, text)
        self.assertIn("read_file", text)


class RealCatalogSmokeTest(unittest.TestCase):
    """真实注册表冒烟：只在能加载到足够工具时跑，加载失败即跳过。"""

    @classmethod
    def setUpClass(cls):
        cls.catalog = AR.tools_from_registry()

    def test_30_real_catalog_available(self):
        if len(self.catalog) < 20:
            self.skipTest("工具注册表不可用（实测 %d 个）" % len(self.catalog))
        ranked = AR.rank_tools("帮我读一下文件前八十行", self.catalog, k=5)
        names = [x.name for x in ranked]
        self.assertIn("read_file", names)

    def test_31_real_catalog_negation(self):
        if len(self.catalog) < 20:
            self.skipTest("工具注册表不可用（实测 %d 个）" % len(self.catalog))
        if not any(x.name == "run_shell" for x in self.catalog):
            self.skipTest("注册表里没有 run_shell")
        ranked = AR.rank_tools("不要用 run_shell，帮我读取配置文件", self.catalog, k=10)
        shell = [x for x in ranked if x.name == "run_shell"]
        if shell:
            self.assertLess(shell[0].score.negation, 0)


#: 20 条真实用户请求：17 条有明确意图，3 条故意模糊（``ambiguous=True``）。
SAMPLES = [
    ("帮我读一下 xlly.md 前 80 行", False),
    ("在项目里搜一下 agent_router 出现在哪些文件", False),
    ("跑一下 python -m unittest tests.peer_router_test", False),
    ("把刚才那个补丁应用到 core/session.py", False),
    ("看一下最近 5 条 git 提交都改了什么", False),
    ("列出当前目录下所有 py 文件", False),
    ("打开浏览器访问 example.com 并截图", False),
    ("给我看下电池电量和 WiFi 状态", False),
    ("把这段中文翻译成英文", False),
    ("帮我记一下：周五下午三点开会", False),
    ("创建一个每天九点执行的定时任务", False),
    ("解析这个 PDF 并提取表格", False),
    ("查一下这个接口的返回内容", False),
    ("把这张图片里的文字识别出来", False),
    ("当前 token 用了多少，预算还剩多少", False),
    ("连接安卓手机，列出已安装应用", False),
    ("把 a.log 里 ERROR 行统计一下", False),
    ("处理一下这个文件", True),
    ("看看那个东西怎么样了", True),
    ("帮我优化一下性能，不要改坏现有功能", True),
]


def _print_samples():
    """打印 20 条请求的 top-5 与四维明细（供人工判断排错）。"""
    catalog = AR.tools_from_registry()
    print("catalog=%d" % len(catalog))
    for index, (request, ambiguous) in enumerate(SAMPLES, start=1):
        flag = " [模糊]" if ambiguous else ""
        print("\n%02d.%s %s" % (index, flag, request))
        for item in AR.rank_tools(request, catalog, k=5):
            b = item.score.breakdown()
            print("    #%d %-18s total=%5.2f  name=%5.2f desc=%5.2f param=%5.2f neg=%6.2f"
                  % (item.rank, item.name, b["total"], b["name"],
                     b["description"], b["parameter"], b["negation"]))


if __name__ == "__main__":
    if "--samples" in sys.argv:
        _print_samples()
    else:
        unittest.main()
