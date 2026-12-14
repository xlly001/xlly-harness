# -*- coding: utf-8 -*-
"""[D6.1/D6.4] xlly 子命令功能测试（不碰真实数据根/网络/设备）。

隔离方式：设 XLLY_DATA=<临时目录> 让 config.ROOT_DIR 指向临时根；
不真连网、不真同步、不写真实配置。全部子命令走 `python -m xlly_harness.cli.repl`。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
fails = []
ok = True
checks = 0


def check(name: str, cond: bool, detail: str = ""):
    global ok, checks
    checks += 1
    print("  [%s] %s%s" % ("ok" if cond else "!!", name,
                           ("：" + detail) if detail else ""))
    if not cond:
        ok = False
        fails.append(name)


def run_cli(args, tmp_root, env_extra=None, timeout=120):
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["XLLY_DATA"] = str(tmp_root)
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, "-m", "xlly_harness.cli.repl"] + args,
                          cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout,
                          env=env)


def run_py(code, tmp_root, timeout=120):
    """用同一个临时数据根跑一段 Python（验证配置在进程内真的生效）。"""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["XLLY_DATA"] = str(tmp_root)
    return subprocess.run([sys.executable, "-c", code], cwd=str(ROOT),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, env=env)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="xlly-d6-",
                                     ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)

        # -- init --yes：首启向导非交互路径
        r = run_cli(["init", "--yes", "--json"], tmp,
                    env_extra={"XLLY_API_KEY": "sk-test-dummy-1234"})
        check("init --yes 退出码 0", r.returncode == 0, (r.stderr or "")[:200])
        try:
            d = json.loads(r.stdout)
            check("init 输出 JSON 结构", isinstance(d, dict))
            check("init 含 model/permission/health",
                  {"model", "permission", "health"} <= set(d))
            cfg = tmp / "config.toml"
            check("init 落盘 config.toml", cfg.is_file())
        except json.JSONDecodeError:
            check("init 输出 JSON 结构", False, r.stdout[:200])

        # -- model：列（--json）+ 切换（写临时根）
        r = run_cli(["model", "--json"], tmp)
        check("model --json 退出码 0", r.returncode == 0)
        try:
            md = json.loads(r.stdout)
            check("model 含 current", bool(md.get("current")))
        except json.JSONDecodeError:
            check("model --json 可解析", False)
        r = run_cli(["model", "test-model-x"], tmp)
        check("model 切换退出码 0", r.returncode == 0, (r.stderr or "")[:200])

        # -- config：get 白名单 / set / 脱敏
        r = run_cli(["config", "get", "permission.level"], tmp)
        check("config get 退出码 0", r.returncode == 0)
        r = run_cli(["config", "set", "agent", "max_steps", "77"], tmp)
        check("config set 退出码 0", r.returncode == 0, (r.stderr or "")[:200])
        r = run_cli(["config", "set", "agent", "no_such_key_zzz", "1"], tmp)
        check("config set 白名单外拒绝（退出码 2）", r.returncode == 2)

        # [2026-11-10 修·静默失败] 点分写法必须真的写入；类型不符必须拒绝。
        # 修复前 `set agent.max_steps 78`（3 段）会落到「打印全配置 + rc=0」，
        # 看起来成功、实际一个字没写。
        r = run_cli(["config", "set", "agent.max_steps", "78"], tmp)
        check("config set 点分写法退出码 0", r.returncode == 0,
              (r.stderr or "")[:200])
        r = run_cli(["config", "get", "agent.max_steps"], tmp)
        check("config set 点分写法真的写入", (r.stdout or "").strip() == "78",
              (r.stdout or "").strip())
        r = run_cli(["config", "set", "agent.max_steps", "abc"], tmp)
        check("config set 非数字被拒（退出码 1）", r.returncode == 1,
              (r.stderr or "")[:200])
        r = run_cli(["config", "get", "agent.max_steps"], tmp)
        check("config set 被拒后旧值不变", (r.stdout or "").strip() == "78",
              (r.stdout or "").strip())
        r = run_cli(["config", "set", "agent.max_steps"], tmp)
        check("config set 缺参数退出码 2", r.returncode == 2,
              (r.stderr or "")[:200])

        # [2026-11-11 修·配置静默不生效] 点分嵌套键（permission.auto.max_risk）
        # 旧代码 set_value 把它当**字面键**写进 [permission]（`"auto.max_risk" = ...`），
        # 命令打印成功、运行时仍读默认 caution——用户把风险上限设更严格也不生效。
        # 这里同时核对：CLI 读数、磁盘真实嵌套位置、进程内 runtime 生效值。
        r = run_cli(["config", "set", "permission.auto.max_risk", "dangerous"], tmp)
        check("config set 嵌套键退出码 0", r.returncode == 0,
              (r.stderr or "")[:200])
        r = run_cli(["config", "get", "permission.auto.max_risk"], tmp)
        check("config get 嵌套键读回新值",
              (r.stdout or "").strip() == "dangerous", (r.stdout or "").strip())
        try:
            import tomllib
            _toml = tomllib.loads((tmp / "config.toml").read_text(encoding="utf-8"))
            _mr = ((_toml.get("permission") or {}).get("auto") or {}).get("max_risk")
            _flat = (_toml.get("permission") or {}).get("auto.max_risk")
        except Exception as ex:                              # noqa: BLE001
            _mr, _flat = None, repr(ex)
        check("嵌套键写到 [permission.auto] 而不是字面键",
              _mr == "dangerous" and _flat is None, "嵌套=%r 字面=%r" % (_mr, _flat))
        r = run_py("from xlly_harness import config_loader as cl, config as c;"
                   "cfg = cl.load(); c.apply(cfg);"
                   "print(c.PERMISSION_AUTO.get('max_risk'))", tmp)
        check("嵌套键运行时生效（不是只改了个同名键）",
              (r.stdout or "").strip() == "dangerous",
              (r.stdout or "").strip() or (r.stderr or "")[:200])
        r = run_cli(["config", "set", "permission.auto.max_risk", "nope"], tmp)
        check("嵌套键非法枚举被拒（退出码 2）", r.returncode == 2,
              (r.stderr or "")[:200])
        r = run_cli(["config", "get", "permission.auto.max_risk"], tmp)
        check("被拒后嵌套键旧值不变",
              (r.stdout or "").strip() == "dangerous", (r.stdout or "").strip())

        # [2026-11-11 修·参数被静默忽略] 4 段写法后面多给的参数原来被丢掉
        # （`set agent max_steps 30 extra` rc=0、只写 30）。
        r = run_cli(["config", "set", "agent", "max_steps", "30", "extra"], tmp)
        check("config set 多余参数退出码 2", r.returncode == 2,
              (r.stderr or "")[:200])
        r = run_cli(["config", "get", "agent.max_steps"], tmp)
        check("config set 多余参数不写盘",
              (r.stdout or "").strip() == "78", (r.stdout or "").strip())
        r = run_cli(["model", "use", "no-such-model-zzz"], tmp)
        check("model use 目录外有警告", ("警告" in (r.stderr or "")
                                        or "Warning" in (r.stderr or "")),
              (r.stderr or "")[:200])

        # [2026-11-11 修·退出码骗人 + 提示写错界面] `model add` 用法错误旧行为
        # RC=0；且提示是 REPL 写法 `/models add`，CLI 用户照着敲是未知命令。
        r = run_cli(["model", "add"], tmp)
        check("model add 缺参数退出码 2", r.returncode == 2, (r.stderr or "")[:200])
        check("model add 提示是 CLI 写法（不是 /models add）",
              "/models" not in (r.stderr or ""), (r.stderr or "")[:200])
        r = run_cli(["model", "add", "nomid"], tmp)
        check("model add 缺 id 退出码 2", r.returncode == 2, (r.stderr or "")[:200])
        r = run_cli(["model", "add",
                     "我的中转|gpt-4o-mini|https://relay.example/v1"], tmp)
        check("model add 合法参数退出码 0", r.returncode == 0,
              (r.stderr or "")[:200])
        check("model add 提示指向 xlly model list",
              "xlly model list" in (r.stdout or ""), (r.stdout or "")[:300])
        # [2026-11-11 修·用户视角] add 后 model list 必须能看到它
        # （自定义模型 provider=custom，旧 _model_rows 按厂商过滤把它漏掉）。
        r = run_cli(["model", "list"], tmp)
        check("model list 能看到刚加的自定义模型",
              "我的中转" in (r.stdout or ""), (r.stdout or "")[:400])

        # [2026-11-11 修·编号可用/目录消失] model list 原来没有编号；而切到
        # 自定义模型后 provider=custom，all_models("custom") 没有内置目录，
        # 列表只剩自定义项——`model use <编号>` 切不回去。现在列表始终同列
        # 目录 + 自定义、每行带编号，编号在两种 provider 下都能切换。
        _rows_out = (r.stdout or "")
        _total = [ln for ln in _rows_out.splitlines()
                  if "id=" in ln and ln.startswith(" ")]
        _numbered = [ln for ln in _total
                     if ln.strip().split(")", 1)[0].strip().isdigit()]
        check("model list 每行带编号", bool(_total) and len(_numbered) == len(_total),
              _rows_out[:400])
        _custom_line = next((ln for ln in _total if "我的中转" in ln), "")
        _custom_num = _custom_line.strip().split(")", 1)[0].strip()
        check("model list 找到自定义模型编号", _custom_num.isdigit(),
              _custom_line)
        r = run_cli(["model", "use", _custom_num], tmp)
        check("model use 编号可切到自定义模型", r.returncode == 0,
              (r.stderr or "")[:200])
        r = run_cli(["model", "list"], tmp)
        check("切到自定义模型后目录模型仍在列表",
              "GPT-6.1 Sol" in (r.stdout or "")
              and "我的中转" in (r.stdout or ""), (r.stdout or "")[:400])
        _gpt_line = next((ln for ln in (r.stdout or "").splitlines()
                          if "GPT-6.1 Sol" in ln and "id=" in ln), "")
        _gpt_num = _gpt_line.strip().split(")", 1)[0].strip()
        r = run_cli(["model", "use", _gpt_num], tmp)
        check("model use 编号可切回目录模型", r.returncode == 0,
              (r.stderr or "")[:200])

        # [2026-11-11 修·清单漏项] `model add` 加的自定义模型只写
        # [models.custom]；当前厂商是云端时 `model switch --json` 既不过目录
        # 也不过 key 槽位，清单里看不到它。现在补齐，且 JSON 字段不变。
        r = run_cli(["model", "switch", "--json"], tmp)
        try:
            _sw = json.loads(r.stdout)
        except json.JSONDecodeError:
            _sw = []
        _sw_custom = [x for x in _sw if x.get("name") == "我的中转"]
        check("model switch --json 含自定义模型", bool(_sw_custom),
              str([x.get("name") for x in _sw])[:300])
        check("model switch 自定义条目字段完整",
              bool(_sw_custom) and {"kind", "id", "name", "provider",
                                    "provider_label", "ctx", "ready",
                                    "current", "path", "base_url", "detail"}
              <= set(_sw_custom[0]), repr(_sw_custom[:1])[:300])

        # [2026-11-11 修·静默回退] `init --permission bogus --yes` 原来 rc=0
        # 且悄悄落 auto。现在 rc=2、提示合法档位、不写配置。
        _badroot = tmp / "bad-perm"
        r = run_cli(["init", "--permission", "bogus", "--yes"], _badroot)
        check("init --permission 非法值退出码 2", r.returncode == 2,
              (r.stderr or "")[:200])
        check("init --permission 提示合法档位",
              "只接受" in (r.stderr or ""), (r.stderr or "")[:200])
        check("init --permission 非法值不落盘",
              not (_badroot / "config.toml").exists())

        # [2026-11-11 修·没有警告] `config set openai.model <目录外 id>` 原来
        # 静默成功；不能拒绝（自定义端点/中转合法），但要提示目录里没有。
        r = run_cli(["config", "set", "openai.model", "gpt-nonexistent-zzz"], tmp)
        check("config set 目录外模型 id 不拒绝（退出码 0）", r.returncode == 0,
              (r.stderr or "")[:200])
        check("config set 目录外模型 id 给出提示",
              "目录里没有" in (r.stderr or ""), (r.stderr or "")[:200])
        r = run_cli(["config", "get", "openai.model"], tmp)
        check("config get 目录外模型 id 仍可读",
              (r.stdout or "").strip() == "gpt-nonexistent-zzz",
              (r.stdout or "").strip() or (r.stderr or "")[:200])
        r = run_cli(["config", "set", "openai.model", "gpt-6.1-sol"], tmp)
        check("config set 已知模型 id 不误报",
              r.returncode == 0 and "目录里没有" not in (r.stderr or ""),
              (r.stderr or "")[:200])

        # [2026-11-11 修·用户可见性] max_risk=critical 合法，但 CAP_CEILING
        # 决定它运行时最多到 dangerous。不改行为，只让用户看见「配了 critical、
        # 实际生效 dangerous」，避免以为审批记忆放宽到了 critical。
        r = run_cli(["config", "set", "permission.auto.max_risk", "critical"], tmp)
        check("config set max_risk=critical 退出码 0", r.returncode == 0,
              (r.stderr or "")[:200])
        check("config set max_risk=critical 提示实际上限",
              "上限" in (r.stderr or "") and "dangerous" in (r.stderr or ""),
              (r.stderr or "")[:300])
        r = run_cli(["config", "get", "permission.auto.max_risk"], tmp)
        check("config get max_risk 显示已配置值",
              (r.stdout or "").strip() == "critical",
              (r.stdout or "").strip() or (r.stderr or "")[:200])
        check("config get max_risk 提示实际上限",
              "实际生效 dangerous" in (r.stderr or ""), (r.stderr or "")[:300])
        r = run_py("from xlly_harness.core import approval_memory as am;"
                   "print(am._effective_cap('critical'))", tmp)
        check("critical 运行时上限确为 dangerous（提示属实）",
              (r.stdout or "").strip() == "dangerous",
              (r.stdout or "").strip() or (r.stderr or "")[:200])
        run_cli(["config", "set", "permission.auto.max_risk", "dangerous"], tmp)

        # [2026-11-11 修·帮助不准确] init/model/config 三个命令原来都打印同一份
        # 混排总帮助：`xlly help config` 里塞着 init 的选项，用户按帮助执行容易用错。
        r = run_cli(["help", "config"], tmp)
        check("help config 只含 config 说明",
              "xlly config" in (r.stdout or "")
              and "xlly init" not in (r.stdout or "")
              and "xlly model" not in (r.stdout or ""), (r.stdout or "")[:300])
        r = run_cli(["help", "model"], tmp)
        check("help model 只含 model 说明",
              "xlly model" in (r.stdout or "")
              and "xlly config" not in (r.stdout or "")
              and "xlly init" not in (r.stdout or ""), (r.stdout or "")[:300])
        r = run_cli(["help", "init"], tmp)
        check("help init 只含 init 说明",
              "xlly init" in (r.stdout or "")
              and "xlly model" not in (r.stdout or ""), (r.stdout or "")[:300])

        # [2026-11-10 修·会骗人] 空根未配 key 时，run 必须明说「没 key」，
        # 不许发网络请求后把「网络错误」当原因（旧行为实测 WinError 10060）。
        with tempfile.TemporaryDirectory(prefix="xlly-nokey-",
                                         ignore_cleanup_errors=True) as nk:
            r = run_cli(["run", "-p", "hi"], Path(nk),
                        env_extra={"OPENAI_API_KEY": ""})
            check("run 无 key 前置拦截（退出码 2）", r.returncode == 2,
                  (r.stderr or "")[:200])
            check("run 无 key 提示可执行动作",
                  "API Key" in (r.stderr or "")
                  and "xlly init" in (r.stderr or ""),
                  (r.stderr or "")[:200])
        r = run_cli(["config"], tmp)
        check("config 脱敏打印退出码 0", r.returncode == 0)
        check("config 打印不含明文测试 key",
              "sk-test-dummy-1234" not in (r.stdout or ""),
              "明文 key 泄漏")

        # -- doctor --json：结构完整
        r = run_cli(["doctor", "--json"], tmp, timeout=180)
        try:
            dd = json.loads(r.stdout)
            check("doctor JSON 含 checks/meta", "checks" in dd and "meta" in dd)
            check("doctor meta 含 platform/python/root",
                  {"platform", "python", "root"} <= set(dd["meta"]))
        except (json.JSONDecodeError, KeyError):
            check("doctor JSON 结构完整", False, (r.stdout or "")[:200])

        # -- update --check：dist 存在则结构对；不存在则退出 1（如实）
        r = run_cli(["update", "--check", "--json"], tmp)
        if r.returncode == 0:
            try:
                ud = json.loads(r.stdout)
                check("update 含 current/up_to_date",
                      "current" in ud and "up_to_date" in ud)
            except json.JSONDecodeError:
                check("update JSON 可解析", False)
        else:
            check("update 无 dist 时如实报错（退出 1）", r.returncode == 1)

        # -- support bundle：生成 zip 且脱敏
        r = run_cli(["support", "bundle"], tmp)
        check("support 退出码 0", r.returncode == 0, (r.stderr or "")[:200])
        zips = list(tmp.glob("support-*.zip"))
        check("support 生成 zip", len(zips) == 1)
        if zips:
            with zipfile.ZipFile(zips[0]) as z:
                names = z.namelist()
                check("zip 含 doctor.json", "doctor.json" in names)
                leak = False
                for n in names:
                    if z.read(n).find(b"sk-test-dummy-1234") != -1:
                        leak = True
                check("zip 不含明文 key", not leak, "泄漏")
                check("zip 不含明文 token", b"sk-test" not in z.read("doctor.json"))

        # -- web：缺 gateway 必须如实报错（退出 1）
        r = run_cli(["web"], tmp, timeout=60)
        check("web 缺 gateway 退出 1", r.returncode == 1,
              (r.stdout or r.stderr or "").strip()[:120])

        # -- sync：默认 --list 秒回（轻量，不探测设备）
        r = run_cli(["sync"], tmp, timeout=60)
        check("sync 默认 list 退出码 0", r.returncode == 0,
              (r.stderr or "")[:200])

    print("\n%s：%d 项" % ("通过" if ok else "失败 %d 项：%s"
          % (len(fails), "；".join(fails)), checks))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
