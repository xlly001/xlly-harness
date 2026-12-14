# -*- coding: utf-8 -*-
"""启动菜单「切换模型」回归：候选清单 / 本地 .jns 切换 / 云端切回 / 菜单接线。

[2026-11-07 用户要求「启动菜单添加切换模型」]
钉住五件事（全部离线，跑在临时数据根，不联网、不调模型）：

1. `model_name_from_path`：文件名 -> 服务名（quant 后缀去掉、变体保留，防两行同名）。
2. `candidates()`：当前模型排第一；本地 .jns 与云端目录都在一张清单里；
   云端模型按目录 ctx 标注、有 key 的标 ready。
3. `apply(<本地名字>)`：一次写全 `[openai]` / `[model_meta]` / `[agent]` /
   `[model_params]`，并去掉会 404 的云端 `vision_model`；`max_tokens` 收到窗口内。
4. `apply(<云端名字>)`：能切回目录里的云端模型（base_url / model / model_meta 复原）。
5. 三端启动菜单都真的接了 `8) 切换模型（云端/本地）` 与 `model switch`。
6. `agent.local_launcher._build_cmd` 不再传引擎不认识的 `--top-p`（否则"切本地并
   重启"永远起不来；v2026.10.30.1 会直接 `--top-p is not an option` 退出）。

运行：python tests/model_switch_test.py
"""
import io
import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-mswitch-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _testpath import ROOT  # noqa: E402
from xlly_harness import config_loader as CL          # noqa: E402
from xlly_harness import model_switch as MS           # noqa: E402
from xlly_harness.agent import local_launcher as LL   # noqa: E402

REPO = os.path.dirname(ROOT)          # xlly-portable 根（盘根）
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _read(path):
    try:
        with io.open(path, encoding="utf-8-sig") as f:
            return f.read()
    except OSError:
        return ""


def _fake_jns(name, size=4096):
    """造一个假 .jns（只用于"文件存在 + 大小"判断，引擎不会读它）。"""
    d = os.path.join(_TMP, "models")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with io.open(p, "wb") as f:
        f.write(b"\0" * size)
    return p


def _seed_config(local_file=""):
    """临时数据根里写一份"当前是云端 DeepSeek"的最小配置。"""
    for p in (CL.CONFIG_PATH, CL.get_secrets_path()):
        try:
            os.remove(p)
        except OSError:
            pass
    txt = (
        'provider_label = "DeepSeek 官方"\n'
        "\n[openai]\n"
        'base_url = "https://api.deepseek.com/v1"\n'
        'model = "DeepSeek-V4.1-Flash"\n'
        'vision_model = "DeepSeek-V4.1-Flash"\n'
        "\n[model_meta]\n"
        'provider = "deepseek"\n'
        'id = "deepseek-flash"\n'
        'name = "DeepSeek-V4.1-Flash"\n'
        "ctx = 1000000\n"
        "\n[model_params]\n"
        "context_window = 1000000\n"
        "max_tokens = 4096\n"
        "\n[providers.deepseek]\n"
        'api_key = "sk-unit-test-0123456789"\n'
        'base_url = "https://api.deepseek.com/v1"\n'
    )
    if local_file:
        txt += ('\n[agent]\nlocal_model_file = "%s"\nlocal_model_name = "qwen3.5-2b"\n'
                % local_file.replace("\\", "\\\\"))
    _write(CL.CONFIG_PATH, txt)


# ══════════════════════════════════════════════
#  1. 文件名 -> 服务名
# ══════════════════════════════════════════════
def t1_names():
    print("\n[T1] model_name_from_path：量化后缀去掉、变体保留")
    cases = [
        (r"D:\m\qwen3.6-35b-a3b-q4km.jns", "qwen3.6-35b-a3b"),
        (r"D:\m\qwen3.5-2b-q4.jns", "qwen3.5-2b"),
        (r"D:\m\qwen3-0.6b-q8.jns", "qwen3-0.6b"),
        (r"D:\m\qwen3-0.6b-q8.derived-tied.jns", "qwen3-0.6b-q8.derived-tied"),
        (r"D:\m\foo-flat.jns", "foo-flat"),
        (r"D:\m\LFM2.5-8B-A1B-Q4_K_M.gguf", "LFM2.5-8B-A1B"),
        (r"D:\m\mystery.jns", "mystery"),
    ]
    for path, want in cases:
        got = LL.model_name_from_path(path)
        check("%s -> %s" % (os.path.basename(path), want), got == want, got)
    check("未知输入不炸", LL.model_name_from_path("") == "")


# ══════════════════════════════════════════════
#  2. 候选清单
# ══════════════════════════════════════════════
def t2_candidates():
    print("\n[T2] candidates：当前第一 / 本地+云端同表 / ctx 与 ready 标注")
    p2b = _fake_jns("qwen3.5-2b-q4.jns", 2048)
    p6b = _fake_jns("qwen3-0.6b-q8.jns", 1024)
    _seed_config(p2b)
    files = [
        {"name": LL.model_name_from_path(p2b), "path": p2b, "size": 2048},
        {"name": LL.model_name_from_path(p6b), "path": p6b, "size": 1024},
    ]
    cfg = CL.load()
    cands = MS.candidates(cfg=cfg, files=files)
    check("有候选", bool(cands), len(cands))
    check("当前模型排第一", bool(cands and cands[0].get("current")),
          cands[0].get("name") if cands else "")
    check("只有一行标 current", sum(1 for c in cands if c.get("current")) == 1,
          [c.get("name") for c in cands if c.get("current")])
    check("当前是云端 DeepSeek-V4.1-Flash",
          any(c.get("kind") == "cloud" and c.get("current")
              and c.get("id") == "deepseek-flash" for c in cands))
    locals_ = [c for c in cands if c.get("kind") == "local"]
    check("本地 .jns 进清单", len(locals_) >= 2, len(locals_))
    check("当前是云端时本地候选不算当前",
          not any(c.get("current") for c in locals_),
          [c.get("name") for c in locals_ if c.get("current")])
    by_name = {str(c.get("name")): c for c in locals_}
    check("磁盘上有的本地候选 ready",
          bool(by_name.get("qwen3.5-2b", {}).get("ready") is True), list(by_name))
    with_path = [c for c in locals_ if c.get("path")]
    check("有文件的本地候选都 ready",
          all(c.get("ready") for c in with_path) if with_path else False,
          [(c.get("name"), c.get("ready")) for c in with_path])
    check("候选里的文件都真的存在",
          all(os.path.exists(c["path"]) for c in with_path))
    check("本地候选带 ctx", all(c.get("ctx") == 32768 for c in locals_))
    check("本地候选带文件名说明",
          any("qwen3.5-2b-q4.jns" in str(c.get("detail")) for c in locals_))
    deep = [c for c in cands if c.get("id") == "deepseek-v4-pro"]
    check("云端目录模型在清单里", bool(deep))
    if deep:
        check("云端目录模型带 ctx", int(deep[0].get("ctx") or 0) == 1000000,
              deep[0].get("ctx"))
        check("厂商段有 key => ready", deep[0].get("ready") is True)
    js = MS.to_json(cands)
    try:
        json.dumps(js, ensure_ascii=False)
        ok_json = True
    except Exception:                                        # noqa: BLE001
        ok_json = False
    check("to_json 可序列化", ok_json)
    check("to_json 不泄漏 api_key",
          "sk-unit-test" not in json.dumps(js, ensure_ascii=False))
    text = MS.render(cands, cfg=cfg)
    check("清单有当前模型行", "当前模型：" in text)
    check("清单有切换提示", "xlly model switch" in text)


# ══════════════════════════════════════════════
#  3. 切到本地 .jns
# ══════════════════════════════════════════════
def t3_switch_local():
    print("\n[T3] apply(本地)：[openai]/[model_meta]/[agent]/[model_params] 一次写全")
    p2b = _fake_jns("qwen3.5-2b-q4.jns", 2048)
    _seed_config(p2b)
    ok, msg = MS.apply("qwen3.5-2b")
    check("切换成功", ok, msg)
    check("提示里没有 key", "sk-unit-test" not in msg, msg)
    cfg = CL.load()
    sec = cfg.get("openai") or {}
    meta = cfg.get("model_meta") or {}
    ag = cfg.get("agent") or {}
    mp = cfg.get("model_params") or {}
    check("base_url 指向本机", MS.is_local_base(sec.get("base_url")),
          sec.get("base_url"))
    check("model 是本地名字", str(sec.get("model") or "") == "qwen3.5-2b",
          sec.get("model"))
    check("provider_label 是本地", "janas" in str(cfg.get("provider_label") or "").lower()
          or "本地" in str(cfg.get("provider_label") or ""),
          cfg.get("provider_label"))
    check("model_meta.provider=janas", meta.get("provider") == "janas", meta.get("provider"))
    check("model_meta.id 是服务名", str(meta.get("id")) == "qwen3.5-2b", meta.get("id"))
    check("model_meta.ctx=32768", int(meta.get("ctx") or 0) == 32768)
    check("local_model_file 写对", os.path.normcase(str(ag.get("local_model_file")))
          == os.path.normcase(p2b), ag.get("local_model_file"))
    check("context_window=32768", int(mp.get("context_window") or 0) == 32768,
          mp.get("context_window"))
    check("max_tokens 收到窗口内", int(mp.get("max_tokens") or 0) < 32768,
          mp.get("max_tokens"))
    check("云端 vision_model 已去掉", "vision_model" not in sec
          or not str(sec.get("vision_model") or "").startswith("DeepSeek"),
          sec.get("vision_model"))
    check("当前模型变成本地",
          any(c.get("current") and c.get("id") == "qwen3.5-2b" for c in MS.candidates()))
    # 幂等：再切同一个 = 不改动
    ok2, msg2 = MS.apply("qwen3.5-2b")
    check("重复切换提示已是当前", ok2 and "已经是当前模型" in msg2, msg2)


# ══════════════════════════════════════════════
#  4. 切回云端
# ══════════════════════════════════════════════
def t4_switch_cloud():
    print("\n[T4] apply(云端)：能切回目录里的云端模型")
    p2b = _fake_jns("qwen3.5-2b-q4.jns", 2048)
    _seed_config(p2b)
    ok, msg = MS.apply("qwen3.5-2b")
    check("先切到本地", ok, msg)
    ok2, msg2 = MS.apply("DeepSeek-V4.1-Flash")
    check("切回 DeepSeek 成功", ok2, msg2)
    cfg = CL.load()
    sec = cfg.get("openai") or {}
    meta = cfg.get("model_meta") or {}
    check("base_url 回到云端", "api.deepseek.com" in str(sec.get("base_url") or ""),
          sec.get("base_url"))
    check("model 回到显示名", str(sec.get("model") or "") == "DeepSeek-V4.1-Flash",
          sec.get("model"))
    check("model_meta.id=deepseek-flash", meta.get("id") == "deepseek-flash",
          meta.get("id"))
    check("context_window 回到 1M", int((cfg.get("model_params") or {})
                                        .get("context_window") or 0) == 1000000)
    ok3, msg3 = MS.apply("根本没有这个模型")
    check("未知名字如实报错", (not ok3) and "没有这个模型" in msg3, msg3)


# ══════════════════════════════════════════════
#  5. 本地启动命令：不许再带引擎不认识的选项
# ══════════════════════════════════════════════
def t5_build_cmd():
    print("\n[T5] _build_cmd：janas 不传 --top-p；GGUF 走 llama.cpp 命令")
    cmd = LL._build_cmd({"ctx": 32768, "cache_gib": 2.0})
    check("命令里没有 --top-p（v2026.10.30.1 会报 not an option）",
          "--top-p" not in cmd, cmd)
    check("命令带 --ctx/--cache/--name/--store",
          all(f in cmd for f in ("--ctx", "--cache", "--name", "--store")), cmd)
    check("命令以模型文件开头", len(cmd) >= 2 and str(cmd[1]).endswith(".jns"), cmd[:2])

    # GGUF：llama.cpp 的启动命令（-m <gguf> … --jinja）
    gguf = r"D:\m\LFM2.5-8B-A1B-Q4_K_M.gguf"
    lcmd = LL._build_llama_cmd({"ctx": 4096}, gguf)
    check("GGUF 命令带 -m + 模型路径", "-m" in lcmd
          and lcmd[lcmd.index("-m") + 1] == gguf, lcmd)
    check("GGUF 命令带 --jinja（工具调用模板）", "--jinja" in lcmd)
    check("GGUF 命令带 -c/-t/-ngl", all(f in lcmd for f in ("-c", "-t", "-ngl")))
    check("引擎按后缀判：.gguf -> llamacpp",
          LL.model_engine(gguf) == "llamacpp"
          and LL.model_engine(r"D:\m\a.jns") == "janas")


# ══════════════════════════════════════════════
#  7. 切 dense Qwen3 自动挂草案档
# ══════════════════════════════════════════════
def t7_auto_draft():
    print("\n[T7] 切 dense Qwen3 自动挂草案档（优先正牌 0.6b，不是 derived-tied）")
    d = os.path.join(_TMP, "models-draft")
    os.makedirs(d, exist_ok=True)
    for name, size in (("qwen3-8b-q4km.jns", 4096),
                       ("qwen3.6-35b-a3b-q4km.jns", 4096),
                       ("qwen3-0.6b-q8.derived-tied.jns", 1024),
                       ("qwen3-0.6b-q8.jns", 1024)):
        with io.open(os.path.join(d, name), "wb") as f:
            f.write(b"\0" * size)
    _seed_config(os.path.join(d, "qwen3-8b-q4km.jns"))
    ok, msg = MS.apply("qwen3-8b")
    check("切 8B 成功", ok, msg)
    cfg = CL.load()
    draft = str((cfg.get("agent") or {}).get("local_draft_file") or "")
    check("自动挂上草案档", bool(draft), draft)
    check("选正牌 qwen3-0.6b（不是 derived-tied）",
          os.path.basename(draft) == "qwen3-0.6b-q8.jns", draft)
    check("输出里写明草案档", "草案档" in msg)
    # 切到 MoE（35B）要把草稿清掉，不能带过去
    ok2, msg2 = MS.apply("Qwen3.6-35B-A3B")
    check("切 35B（MoE）成功", ok2, msg2)
    cfg2 = CL.load()
    check("MoE 不带草稿档",
          not str((cfg2.get("agent") or {}).get("local_draft_file") or ""))


# ══════════════════════════════════════════════
#  8. 菜单接线（三端）
# ══════════════════════════════════════════════
def t8_menu_wiring():
    print("\n[T6] 三端菜单：8) 切换模型 + model switch 接线")
    item = "8) 切换模型（云端/本地）"

    def _bat_text(path, enc):
        with io.open(path, "rb") as f:
            return f.read().decode(enc, "replace")

    bat = _bat_text(os.path.join(ROOT, "xlly.bat"), "gbk")
    check("xlly.bat 有菜单项 8", item in bat)
    check("xlly.bat choice 含 0-8", "123456780" in bat and "[0-8]" in bat)
    check("xlly.bat 有 :model_switch 分支", ":model_switch" in bat)
    check("xlly.bat 调 model switch", "model switch" in bat)

    sh = _read(os.path.join(ROOT, "xlly.sh"))
    check("xlly.sh 有菜单项 8", item in sh)
    check("xlly.sh 有 do_model", "do_model()" in sh)
    check("xlly.sh 菜单 8 调 do_model", "8) do_model" in sh)
    check("xlly.sh 子命令透传 model", "model)   do_model" in sh)

    linux_path = os.path.join(REPO, "launchers", "start-linux.sh")
    if not os.path.isfile(linux_path):
        print("  [skip-env] 缺少父级便携根 launchers/start-linux.sh（独立仓库 checkout）")
        return
    linux = _read(linux_path)
    check("start-linux.sh 有菜单项 8", item in linux)
    check("start-linux.sh 菜单 8 转发 model", "8) run_engine model" in linux)
    check("start-linux.sh 顶层分发含 model", "|model)" in linux)


# ══════════════════════════════════════════════
#  9. GGUF 模型走 llama.cpp 引擎
# ══════════════════════════════════════════════
def t9_gguf_engine():
    print("\n[T9] 切 .gguf（8B 级 MoE）：引擎自动选 llama.cpp，不挂 janas 草稿")
    d = os.path.join(_TMP, "models-gguf")
    os.makedirs(d, exist_ok=True)
    gp = os.path.join(d, "LFM2.5-8B-A1B-Q4_K_M.gguf")
    with io.open(gp, "wb") as f:
        f.write(b"\0" * 4096)
    _seed_config(gp)
    cands = MS.candidates()
    hit = [c for c in cands if str(c.get("path")) == gp]
    check("GGUF 进本地候选", bool(hit))
    if hit:
        check("候选标 engine=llamacpp", hit[0].get("engine") == "llamacpp")
        check("候选 provider_label 含 llama",
              "llama" in str(hit[0].get("provider_label")).lower())
    ok, msg = MS.apply("LFM2.5-8B-A1B")
    check("切 GGUF 成功", ok, msg)
    cfg = CL.load()
    ag = cfg.get("agent") or {}
    meta = cfg.get("model_meta") or {}
    check("local_model_file 指向 .gguf", str(ag.get("local_model_file")).endswith(".gguf"))
    check("model_meta.provider=llamacpp", meta.get("provider") == "llamacpp",
          meta.get("provider"))
    check("provider_label 是 llama.cpp", "llama" in str(cfg.get("provider_label")).lower(),
          cfg.get("provider_label"))
    check("GGUF 不挂 janas 草稿档", not str(ag.get("local_draft_file") or ""))
    check("base_url 仍是本机端点", MS.is_local_base(
        (cfg.get("openai") or {}).get("base_url")))


def main():
    t1_names()
    t2_candidates()
    t3_switch_local()
    t4_switch_cloud()
    t5_build_cmd()
    t8_menu_wiring()
    t7_auto_draft()
    t9_gguf_engine()
    print("\n" + "=" * 56)
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("切换模型回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
