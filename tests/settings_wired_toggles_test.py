# -*- coding: utf-8 -*-
"""4 个「已接线开关」的回归测试（2026-10-26）。

背景：`notify.on_done` / `perception.auto_copy_code` /
`perception.auto_vibrate` / `vault.auto_prompt` 在 DEFAULTS 里登记、
2026-10-05 因「全仓零消费者」被从设置界面摘掉（界面在说谎）。本轮补上
真实读取点并把开关放回界面，本测试钉住「**拨开关真的改变行为**」：

  1. notify.on_done：正常完成(ring done=True) 受它控制；出错/提问不受影响
  2. perception.auto_copy_code：关掉后不再写剪贴板
  3. perception.auto_vibrate：关掉后不再震动
  4. vault.auto_prompt：关掉后启动不再打印解锁提示
  5. 反向守卫：这 4 个键不许再回到「零消费者」状态

运行：python tests/settings_wired_toggles_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tui_app_test import _app  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def t_notify_on_done():
    """notify.on_done：只影响「正常完成」，不影响出错/提问。"""
    print("\n[1] notify.on_done 控制回合完成提醒")
    app, _c, _t = _app()
    sent = []
    app._notify = lambda text: sent.append(str(text))

    # 默认开：正常完成要提醒
    app._cfg = {"notify": {"on_done": True}}
    app._ring(done=True)
    check("默认开：完成时提醒", len(sent) == 1, sent)

    # 关掉：正常完成不提醒
    sent.clear()
    app._cfg = {"notify": {"on_done": False}}
    app._ring(done=True)
    check("关掉：完成时不提醒", sent == [], sent)

    # 关掉也不影响出错/提问（done 缺省 False）
    app._ring()
    check("关掉仍保留出错/提问提醒", len(sent) == 1, sent)

    # 配置缺失时按默认开处理
    sent.clear()
    app._cfg = {}
    app._ring(done=True)
    check("缺配置时默认提醒", len(sent) == 1, sent)


def t_perception_toggles():
    """perception.auto_copy_code / auto_vibrate 控制验证码处理。"""
    print("\n[2] perception 两个开关控制验证码复制/震动")
    from xlly_harness.perception import notify_watch as NW
    from xlly_harness import config

    calls = {"clip": 0, "vibe": 0, "toast": 0}
    saved = (NW._clip, NW._vibrate, NW._toast, NW.classifier.classify,
             NW.classifier.summarize, NW._record, config.CFG)
    try:
        NW._clip = lambda t: calls.__setitem__("clip", calls["clip"] + 1)
        NW._vibrate = lambda ms=80: calls.__setitem__("vibe",
                                                      calls["vibe"] + 1)
        NW._toast = lambda t: calls.__setitem__("toast",
                                                calls["toast"] + 1)
        NW.classifier.classify = lambda n: ("verify_code", "123456")
        NW.classifier.summarize = lambda n: "验证码 123456"
        NW._record = lambda *a, **k: None

        # 两个都开
        config.CFG = {"perception": {"auto_copy_code": True,
                                     "auto_vibrate": True}}
        NW._handle_one({"packageName": "com.test", "title": "t"})
        check("全开：复制一次", calls["clip"] == 1, calls)
        check("全开：震动一次", calls["vibe"] == 1, calls)

        # 关掉复制
        calls.update(clip=0, vibe=0, toast=0)
        config.CFG = {"perception": {"auto_copy_code": False,
                                     "auto_vibrate": True}}
        NW._handle_one({"packageName": "com.test", "title": "t"})
        check("关复制：不写剪贴板", calls["clip"] == 0, calls)
        check("关复制：仍震动", calls["vibe"] == 1, calls)
        check("关复制：仍弹提示", calls["toast"] == 1, calls)

        # 关掉震动
        calls.update(clip=0, vibe=0, toast=0)
        config.CFG = {"perception": {"auto_copy_code": True,
                                     "auto_vibrate": False}}
        NW._handle_one({"packageName": "com.test", "title": "t"})
        check("关震动：不震动", calls["vibe"] == 0, calls)
        check("关震动：仍复制", calls["clip"] == 1, calls)

        # 配置缺省时保持历史行为（全开）
        calls.update(clip=0, vibe=0, toast=0)
        config.CFG = {}
        NW._handle_one({"packageName": "com.test", "title": "t"})
        check("无配置：默认复制+震动",
              calls["clip"] == 1 and calls["vibe"] == 1, calls)
    finally:
        (NW._clip, NW._vibrate, NW._toast, NW.classifier.classify,
         NW.classifier.summarize, NW._record, config.CFG) = saved


def t_vault_auto_prompt():
    """vault.auto_prompt：只控制「启动时是否提示解锁」。"""
    print("\n[3] vault.auto_prompt 控制启动解锁提示")
    import inspect
    from xlly_harness.server import app as SA
    src = inspect.getsource(SA)
    check("启动提示读了 auto_prompt", "auto_prompt" in src)
    check("auto_prompt 缺省为开", '"auto_prompt", True' in src)


def t_not_dead_again():
    """反向守卫：这 4 个键不许再变成零消费者。"""
    print("\n[4] 4 个键都有真实读取点")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    targets = {
        "on_done": ("cli/tui_status.py", "cli/tui_loop.py"),
        "auto_copy_code": ("perception/notify_watch.py",),
        "auto_vibrate": ("perception/notify_watch.py",),
        "auto_prompt": ("server/app.py",),
    }
    for key, files in targets.items():
        hit = False
        for rel in files:
            p = os.path.join(root, "xlly_harness", rel)
            try:
                if key in open(p, encoding="utf-8").read():
                    hit = True
                    break
            except OSError:
                continue
        check("%s 有消费者" % key, hit, files)


def main():
    t_notify_on_done()
    t_perception_toggles()
    t_vault_auto_prompt()
    t_not_dead_again()
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("已接线开关（notify/perception/vault）回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
