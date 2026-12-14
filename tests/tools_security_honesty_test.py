# -*- coding: utf-8 -*-
"""安全工具的「诚实性」回归（2026-11-07 新增）。

修的是什么
----------
两个工具原本都在**说谎**，而安全工具说谎比报错危险：

1. `sec_secrets` 把命中行原文（含密钥）直接放进返回值，等于由安全工具
   亲手把 `data/secrets.toml` 里的密钥送进模型上下文。现在默认只给
   位置 + 掩码，原文要显式 `show_values=true`；`data/`、`*.toml`、`*.env`
   属于高敏路径，即使 `show_values=true` 也强制遮罩——但**路径照常列出**，
   不靠"扫不到"来回避问题。

2. `sec_conn_audit` 把 `ss -tunap` 按 netstat 的列序读，`parts[3]` 取到的是
   Send-Q（恒为 0），状态判定失败后所有条目被过滤 → Linux/macOS 恒报
   "没有对外连接"；Windows 侧又只认 `LISTEN`、丢掉 `LISTENING`。
   现在按工具真实列序解析，解析不到任何条目时明确报"解析失败/未获取到数据"。

全部在临时目录里跑，不碰项目文件；`XLLY_DATA` 使用**私有**临时根
（强制赋值，不用 setdefault）。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-sec-honesty-")
atexit.register(shutil.rmtree, _TMP, True)
os.environ["XLLY_DATA"] = os.path.join(_TMP, "data-root")
os.makedirs(os.environ["XLLY_DATA"], exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

from xlly_harness.tools import infosec, registry, sec_bridge, secops  # noqa: E402

# 假密钥：形状要匹配规则，值要可唯一检索（用来断言"没泄漏"）
SECRET_PY = "sk-FULLSECRETabcdefghijklmnopqrstuvwxyz0123456789"
SECRET_TOML = "sk-TOMLSECRETmustNotLeak0123456789abcdef"

SS_SAMPLE = """Netid State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process
tcp   ESTAB  0      0      192.168.1.10:51234   93.184.216.34:443   users:(("chrome",pid=1,fd=2))
tcp   LISTEN 0      128    0.0.0.0:22           0.0.0.0:*           users:(("sshd",pid=2,fd=3))
tcp   ESTAB  0      0      192.168.1.10:51500   203.0.113.9:4444    users:(("evil",pid=4,fd=5))
udp   UNCONN 0      0      0.0.0.0:68           0.0.0.0:*           users:(("dhclient",pid=5,fd=6))
"""

NETSTAT_LINUX = """Active Internet connections (servers and established)
Proto Recv-Q Send-Q Local Address           Foreign Address         State       PID/Program name
tcp        0      0 127.0.0.1:631           0.0.0.0:*               LISTEN      1234/cupsd
tcp        0      0 192.168.1.10:40000      1.1.1.1:53              ESTABLISHED 2222/curl
udp        0      0 0.0.0.0:68              0.0.0.0:*                           567/dhclient
"""

NETSTAT_WIN = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1234
  TCP    192.168.1.10:50000     203.0.113.5:8080       ESTABLISHED     5678
  UDP    0.0.0.0:500            *:*                                    999
"""


class _FakeRun(object):
    """subprocess.run 的假返回：只给 stdout，够解析器用。"""

    def __init__(self, text):
        self.stdout = str(text).encode("utf-8")
        self.returncode = 0


class SecretsMaskingTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="case-", dir=_TMP)
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "data"))
        with open(os.path.join(self.root, "app.py"), "w",
                  encoding="utf-8") as fh:
            fh.write('API_KEY = "%s"\n' % SECRET_PY)
        with open(os.path.join(self.root, "data", "secrets.toml"), "w",
                  encoding="utf-8") as fh:
            fh.write('api_key = "%s"\n' % SECRET_TOML)

    def test_default_masks_values_but_keeps_paths(self):
        out = secops.sec_secrets(self.root, limit=20)
        # 值不能出现
        self.assertNotIn(SECRET_PY, out)
        self.assertNotIn(SECRET_TOML, out)
        # 路径必须照常列出（不靠少报回避）
        self.assertIn("app.py", out)
        self.assertIn("data", out)
        self.assertIn("secrets.toml", out)
        # 掩码形态与策略可审计
        self.assertIn("****", out)
        self.assertIn("show_values", out)
        self.assertIn(".toml", out)

    def test_show_values_unmasks_only_non_sensitive(self):
        out = secops.sec_secrets(self.root, limit=20, show_values=True)
        self.assertIn(SECRET_PY, out)          # 普通路径按请求给原文
        self.assertNotIn(SECRET_TOML, out)     # data/*.toml 仍强制遮罩
        self.assertIn("secrets.toml", out)     # 但位置还在

    def test_custom_protect_rule_is_applied_and_auditable(self):
        out = secops.sec_secrets(self.root, limit=20, show_values=True,
                                 protect="app.py")
        self.assertNotIn(SECRET_PY, out)
        self.assertIn("自定义", out)
        self.assertIn("app.py", out)

    def test_empty_dir_is_clean_not_error(self):
        empty = tempfile.mkdtemp(prefix="empty-", dir=_TMP)
        self.addCleanup(shutil.rmtree, empty, True)
        out = secops.sec_secrets(empty, limit=5)
        self.assertIn("[ok]", out)
        self.assertIn("没有发现敏感信息", out)


class ConnAuditParsingTest(unittest.TestCase):
    def test_ss_sample_parses_all_and_flags_bad_port(self):
        rows, sus, parsed = infosec._conn_parse(
            SS_SAMPLE.splitlines(), "ss")
        # 旧实现这里 parsed == 0（把 Send-Q 的 0 当状态过滤掉了）
        self.assertEqual(parsed, 4)
        self.assertIn("LISTEN", [r[3] for r in rows])
        self.assertIn(("192.168.1.10:51500", "203.0.113.9:4444", 4444), sus)
        # 443 在安全端口表内，不应误报
        self.assertNotIn(443, [s[2] for s in sus])

    def test_netstat_linux_sample_parses_state_and_udp(self):
        rows, sus, parsed = infosec._conn_parse(
            NETSTAT_LINUX.splitlines(), "netstat_unix")
        self.assertEqual(parsed, 3)
        states = [r[3] for r in rows]
        self.assertIn("LISTEN", states)
        self.assertIn("ESTABLISHED", states)
        self.assertIn("", states)              # UDP 无状态列也要保留
        self.assertEqual([s[2] for s in sus], [])  # 53 是安全端口

    def test_netstat_windows_recognizes_listening(self):
        rows, sus, parsed = infosec._conn_parse(
            NETSTAT_WIN.splitlines(), "netstat_win")
        self.assertEqual(parsed, 3)
        self.assertIn("LISTENING", [r[3] for r in rows])
        self.assertEqual([s[2] for s in sus], [8080])

    def test_garbage_output_reports_parse_failure_not_no_connections(self):
        old = subprocess.run
        subprocess.run = lambda *a, **k: _FakeRun("garbage\nnot a connection\n")
        try:
            msg = infosec.sec_conn_audit(limit=5, only_external=True)
        finally:
            subprocess.run = old
        self.assertTrue(msg.startswith("[错误] 解析失败/未获取到数据"), msg)
        self.assertNotIn("没有对外连接", msg)
        self.assertIn("解析没成功不等于没有连接", msg)

    def test_empty_output_reports_no_data_not_no_connections(self):
        old = subprocess.run
        subprocess.run = lambda *a, **k: _FakeRun("")
        try:
            msg = infosec.sec_conn_audit(limit=5, only_external=True)
        finally:
            subprocess.run = old
        self.assertTrue(msg.startswith("[错误] 取不到连接列表"), msg)
        self.assertNotIn("没有对外连接", msg)


class SecRunWhitelistTest(unittest.TestCase):
    """`sec_run` 不得再把批量口令爆破工具放进来。"""

    def test_hydra_removed_from_whitelist(self):
        self.assertNotIn("hydra", sec_bridge._BRIDGE)

    def test_sec_run_rejects_hydra_with_actionable_message(self):
        out = sec_bridge._sec_run(
            "hydra", "-l root -P rockyou.txt 10.0.0.1")
        self.assertIn("[错误]", out)
        # 拒绝要可操作：说明不在允许清单内，并列出真正可用的工具
        self.assertIn("不在白名单里", out)
        self.assertIn("nmap", out)
        self.assertNotIn("hydra", out)

    def test_sqlmap_removed_from_whitelist(self):
        self.assertNotIn("sqlmap", sec_bridge._BRIDGE)

    def test_sec_run_rejects_sqlmap_with_actionable_message(self):
        out = sec_bridge._sec_run(
            "sqlmap", "-u http://10.0.0.1/item.php?id=1 --dbs")
        self.assertIn("[错误]", out)
        self.assertIn("不在白名单里", out)
        self.assertIn("nmap", out)
        self.assertNotIn("sqlmap", out)

    def test_tool_listing_and_description_have_no_removed_tools(self):
        """工具列表与描述都不能再出现已移除的工具（描述由 `_BRIDGE` 生成）。"""
        listing = sec_bridge._sec_tools()
        self.assertNotIn("sqlmap", listing)
        self.assertNotIn("hydra", listing)
        desc = ""
        for item in registry.TOOLS:
            fn = item.get("function") or {}
            if fn.get("name") == "sec_tools":
                desc = str(fn.get("description") or "")
                break
        self.assertTrue(desc, "sec_tools 没有注册或没有描述")
        self.assertNotIn("sqlmap", desc)
        self.assertNotIn("hydra", desc)
        self.assertIn("nmap", desc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
