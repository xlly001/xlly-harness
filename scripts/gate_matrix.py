# -*- coding: utf-8 -*-
"""[R137.1 / T728–T731] 静态门禁「逐项状态 + 逐项退出码」矩阵。

为什么需要它
------------
`static_scan_guard_test.py` 过去只给一个总 rc。于是「新增一条红」和
「长期红着的一条」在调用方眼里完全一样：谁每天看到的都是 rc=1，第三十天
就不会再读内容。2026-11-10 上一轮 D2 从 32 涨到 39 之所以要靠手工导出旧
提交的树才发现，根因就在这里。

本脚本不复制任何判据、不改任何常量：它只是把门禁已有的逐项输出
（`[ok]` / `[!!]`）翻译成一张带**逐项退出码**的矩阵，并可和上一次的矩阵
对比，标出哪些是 `NEW-RED`（刚变红）、哪些是 `LONG-RED`（长期欠账）。

注意：**判据名内的数字是创建时的常量快照，不是当前基线**（例：「不超基线（32）」
而 `ORPHAN_D2` 已是 31）。核对一律以 `scripts/audit_baselines.py` 的常量为准，
不要拿名字里的数字判门禁算错。

用法::

    python scripts/gate_matrix.py                     # 打印矩阵，任一项红则 rc=1
    python scripts/gate_matrix.py --json out.json     # 落盘，供下次对比
    python scripts/gate_matrix.py --baseline out.json # 标出 NEW-RED / FIXED

输出约定::

    [RED  ] exit=1  D2 ...            ← 逐项退出码
    ...
    [NEW-RED] exit=1  ...             ← 上次绿、这次红
    [MISSING] 基线有、本次未产出 ...   ← 未测：不计绿、不计红
    SKIPPED N（环境缺失，判据未执行）  ← 逐项点名，不计入 green
    SUMMARY items=NN red=N skipped=K missing=M exit=1

`--baseline` 必须**同时打印两侧时点**（基线的 `generated_at`/`git_head` 与本次的）。
缺一侧即判「对比未成立」，本次不标任何比较结论——否则「和谁比」说不清，
`--baseline` 只是三段字符串拼接。

为什么不直接改门禁内部
----------------------
`tests/static_scan_guard_test.py` 当前有并行线未提交的改动（双源收口）。
按多写者纪律，不在别人的 hunk 上再叠一层；本脚本只读它的标准输出，
等该文件干净后再把同样的逐项汇总内联进去（同一份口径，两处实现不允许）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

#: 门禁逐项行的前缀（`tests/static_scan_guard_test.py::check` 的契约）。
_LINE = re.compile(r"^\s*\[(ok|!!)\]\s+(.+?)\s*$")

#: `emit_list` 在名字后面补的「（实测 N 条…）」，比对身份时要去掉。
_COUNT_SUFFIX = re.compile(r"（实测.*$")

#: 「环境缺失、该段判据根本没跑」的标记行。它不是绿，也不是红，是**未测**。
#: [2026-11-10] 旧版直接丢弃，于是缺依赖时那几条判据从矩阵里**消失**——
#: 既不计红也不点名，看起来和全绿一样。恒绿的判据等于没判，恒缺席的判据更糟。
_SKIP = re.compile(r"^\s*\[skip-env\]\s+(.+?)\s*$")


def item_name(raw):
    """从一行 `[ok]/[!!]` 里取出稳定的判定名（去掉计数后缀与详情）。"""
    name = _COUNT_SUFFIX.sub("", raw).strip()
    # `check(name, cond, detail)` 的 detail 以两个空格分隔，不属于身份。
    return name.split("  ")[0].strip()


def run_guard():
    """跑一次静态门禁，返回 (总 rc, 逐项 [(name, exit_code)], 跳过项 [原因])。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run([sys.executable, os.path.join(ROOT, "tests",
                                                        "static_scan_guard_test.py")],
                          cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)
    items = []
    skips = []
    seen = {}
    for line in proc.stdout.splitlines():
        skipped = _SKIP.match(line)
        if skipped:
            skips.append(skipped.group(1))
            continue
        hit = _LINE.match(line)
        if not hit:
            continue
        name = item_name(hit.group(2))
        if not name:
            continue
        # 同名重复出现时加序号，避免字典吞掉一条红
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            name = "%s#%d" % (name, seen[name])
        items.append((name, 0 if hit.group(1) == "ok" else 1))
    return proc.returncode, items, skips


def _now():
    """本地时间的 ISO 串（基线快照的时点凭证）。"""
    import datetime
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def _head():
    """当前 HEAD（取不到时如实说取不到，不编）。"""
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       cwd=ROOT, stderr=subprocess.DEVNULL
                                       ).decode("utf-8", "replace").strip()
    except (OSError, subprocess.CalledProcessError):
        return "no-git"


def load_baseline(path):
    """→ ({name: exit}, 时点元信息)。时点缺失时返回空 meta，由调用方判「未测」。"""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    meta = {"generated_at": data.get("generated_at"),
            "git_head": data.get("git_head")}
    return ({row["name"]: int(row["exit"]) for row in data.get("items", [])},
            meta)


def main(argv=None):
    parser = argparse.ArgumentParser(description="静态门禁逐项矩阵")
    parser.add_argument("--json", metavar="PATH", help="把本次矩阵写成 JSON")
    parser.add_argument("--baseline", metavar="PATH", help="上一次矩阵 JSON，用于标 NEW-RED")
    args = parser.parse_args(argv)

    rc, items, skips = run_guard()
    meta_now = {"generated_at": _now(), "git_head": _head()}
    prev, prev_meta = {}, {}
    compare_ok = False
    if args.baseline:
        if not os.path.isfile(args.baseline):
            print("  [i] 基线矩阵不存在：%s（未测：无基线可对）" % args.baseline)
        else:
            prev, prev_meta = load_baseline(args.baseline)
            # 「与基线对比」必须同时打印两侧时点；缺一侧 = 不知道和谁比 = 未测。
            print("  [i] 基线：%s @ %s（%s）"
                  % (prev_meta.get("generated_at") or "<无时点>",
                     prev_meta.get("git_head") or "<无提交>",
                     args.baseline))
            print("  [i] 本次：%s @ %s" % (meta_now["generated_at"],
                                          meta_now["git_head"]))
            compare_ok = bool(prev_meta.get("generated_at")
                              and prev_meta.get("git_head"))
            if not compare_ok:
                print("  [i] 对比未成立：基线缺 generated_at/git_head，"
                      "本次不标 NEW-RED / LONG-RED / FIXED / MISSING")

    names_now = {n for n, _ in items}
    for name, code in items:
        tag = "RED  " if code else "GREEN"
        mark = ""
        if compare_ok:
            if code == 1 and name not in prev:
                # 基线里**没有这一项**（新增判据 / 基线取自更早的树）→ 必须标出来。
                # 旧逻辑 prev.get(name) 为 None 不命中任何分支，于是"第一次出现就是红"
                # 被判成没人管的一片绿，矩阵等于只说"红的还是那几条"。
                mark = "  <NEW-RED>"
            elif prev.get(name) == 0 and code == 1:
                mark = "  <NEW-RED>"
            elif prev.get(name) == 1 and code == 0:
                mark = "  <FIXED>"
            elif prev.get(name) == 1 and code == 1:
                mark = "  <LONG-RED>"
        print("[%s] exit=%d  %s%s" % (tag, code, name, mark))

    missing = [n for n in prev if n not in names_now] if compare_ok else []
    for name in missing:
        print("[MISSING] 基线有、本次未产出  %s  （未测：不计绿、不计红）" % name)

    if skips:
        print("SKIPPED %d（环境缺失，判据未执行；不计入 green）" % len(skips))
        for why in skips:
            print("  - %s" % why)

    red = [n for n, c in items if c]
    print("SUMMARY items=%d red=%d skipped=%d missing=%d exit=%d%s"
          % (len(items), len(red), len(skips), len(missing),
             1 if red else 0,
             "" if not red else "  red=" + ",".join(red)))

    if args.json:
        # 基线必须能回答「哪一刻、哪个树」：否则 NEW-RED 永远要么全是、要么全无。
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"items": [{"name": n, "exit": c} for n, c in items],
                       "skipped": skips, **meta_now}, fh,
                      ensure_ascii=False, indent=2)
        print("[i] 已写基线快照：%s（%s @ %s）"
              % (args.json, meta_now["generated_at"], meta_now["git_head"]))
    # 总 rc 仍以门禁自身为准（逐项只在矩阵里表达），避免改变调用方语义
    return rc


if __name__ == "__main__":
    sys.exit(main())
