# -*- coding: utf-8 -*-
"""会话自动命名：从第一条用户消息提取 title，三界面列表可读。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from xlly_harness.storage import sessions
from xlly_harness.state import STATE

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix="xlly-title-")
    old_root = sessions._root
    old_ws, old_sn = STATE.get("workspace"), STATE.get("session")
    try:
        sessions._root = lambda: tmp
        STATE["workspace"] = "default"
        STATE["session"] = "chat-1"
        sessions.create_session("default", "chat-1")
        t = sessions.title_from_text("请帮我修复 README 里的错别字，谢谢。")
        check("从首句提取标题", "README" in t and len(t) <= 28, t)
        sessions.save([{"role": "system", "content": "sys"},
                       {"role": "user", "content": "请帮我修复 README 里的错别字"},
                       {"role": "assistant", "content": "好的"}],
                      workspace="default", session="chat-1")
        got = sessions.get_session_title("default", "chat-1")
        check("首条用户消息生成标题", "README" in got, got)
        meta = sessions.list_sessions_meta("default")
        check("会话元信息带 title", meta and meta[0].get("title") == got, meta)
        from xlly_harness.server import routes_workspaces
        api = routes_workspaces.list_sessions_api({})
        check("会话列表 API 带 title",
              bool(api.get("sessions")) and api["sessions"][0].get("title") == got,
              api.get("sessions"))
        sessions.rename_session("default", "chat-1", "work")
        check("重命名标题跟随", sessions.get_session_title("default", "work") == "work",
              sessions.get_session_title("default", "work"))
        sessions.delete_session("default", "work")
        check("删除后不再返回标题", "work" not in sessions._list_session_titles("default"))
    finally:
        sessions._root = old_root
        STATE["workspace"], STATE["session"] = old_ws, old_sn
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n会话自动命名测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())