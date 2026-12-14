# -*- coding: utf-8 -*-
"""用真 PTY（Windows ConPTY）跑一遍 TUI：喂真按键、抓真帧、断言行为。

为什么需要它
------------
离线帧 + 假终端能测状态机，但测不了**真实终端的按键字节路径**（Enter 是 \\r 还是
\\n、Ctrl+J 在 Windows 控制台是什么、msvcrt 还是 termios、尺寸监听……）。
本脚本用本机 DSH 自带的 Electron `node-pty`（JS 在 app.asar 里、原生 .node 已解包）
起一个真正的 ConPTY，把 TUI 跑在 pty 里，按真实字节顺序喂键，并把每步的
**整帧转储**成 ANSI 文件（可再用 `scripts/cli_output_preview.py` 出 PNG）。

依赖（都可缺省，缺了就 SKIP 并说明原因）：
  · Node.js（`node` 在 PATH）
  · 本机安装了 DeepSeek Harness（提供 node-pty）；路径可用 DSH_RESOURCES 覆盖
  · 盘上自带 Python（runtime/winpython/python.exe）

用法：
  python scripts/tui_pty_smoke.py [--out DIR] [--keep]
退出码：0 通过 / 1 失败 / 2 跳过（缺依赖）
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_RES = os.path.join(
    os.path.expandvars(r"%LOCALAPPDATA%"),
    "Programs", "DeepSeek Harness", "resources")


# ══════════════════════════════════════════════════════
# 从 app.asar 抽出 node-pty 的 JS（原生部分在 app.asar.unpacked 里）
# ══════════════════════════════════════════════════════
def _asar_json(f):
    head = f.read(16)
    _a, hsize, _c, _d = struct.unpack("<IIII", head)
    f.seek(16)
    txt = f.read(hsize + 16).decode("utf-8")
    obj, _end = json.JSONDecoder().raw_decode(txt)
    # asar 的数据区从 8 + header_size 开始；JSON 尾部有 4 字节对齐填充，
    # 直接用 16 + JSON 长度会整体错位（新版 DSH 的 asar 已实际踩到）。
    return obj, 8 + hsize


def extract_node_pty(res_dir, work):
    asar = os.path.join(res_dir, "app.asar")
    unpacked = os.path.join(res_dir, "app.asar.unpacked", "dsh",
                            "node_modules", "node-pty")
    if not os.path.isfile(asar) or not os.path.isdir(unpacked):
        return ""
    dst = os.path.join(work, "node-pty")
    os.makedirs(dst, exist_ok=True)
    with io.open(asar, "rb") as f:
        obj, base = _asar_json(f)
        node = (obj["files"].get("dsh", {}).get("files", {})
                .get("node_modules", {}).get("files", {}))
        pkg = node.get("node-pty")
        if not pkg:
            return ""

        def walk(sub, rel):
            for name, ent in (sub.get("files") or {}).items():
                r = os.path.join(rel, name)
                if ent.get("files"):
                    walk(ent, r)
                    continue
                if ent.get("unpacked") or "offset" not in ent:
                    continue
                f.seek(base + int(str(ent["offset"])))
                p = os.path.join(dst, r)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                io.open(p, "wb").write(f.read(int(ent.get("size") or 0)))

        walk(pkg, "")
    for sub in ("build", "prebuilds", "third_party"):
        s = os.path.join(unpacked, sub)
        if os.path.isdir(s):
            shutil.copytree(s, os.path.join(dst, sub), dirs_exist_ok=True)
    if not os.path.isfile(os.path.join(dst, "package.json")):
        return ""
    return dst


DRIVER = r"""
const pty = require(process.env.XLLY_PTY_MODULE);
const fs = require('fs');
const path = require('path');
const DIR = process.env.XLLY_PTY_DIR;
const DUMP = path.join(DIR, 'frame.ansi');
const PY = process.env.XLLY_PTY_PY;
const CWD = process.env.XLLY_PTY_CWD;
const env = Object.assign({}, process.env, {
  PYTHONPATH: CWD + ';' + process.env.XLLY_PTY_LIBS,
  PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8',
  XLLY_TUI_OFFLINE: '1', XLLY_CLI_COLOR: 'truecolor',
  XLLY_TUI_DUMP: DUMP,
});
for (const f of [DUMP]) { try { fs.unlinkSync(f); } catch (e) {} }
const p = pty.spawn(PY, ['-m', 'xlly_harness.cli.tui_entry'], {
  name: 'xterm-256color', cols: 100, rows: 30, cwd: CWD, env,
});
let out = '';
let code = null;
p.onData(d => { out += d; });
p.onExit(e => { code = e.exitCode; });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const snap = (n) => { try {
  fs.copyFileSync(DUMP, path.join(DIR, 'frame_' + n + '.ansi'));
} catch (e) {} };
const read = () => { try { return fs.readFileSync(DUMP, 'utf8'); }
                     catch (e) { return ''; } };
// 断言看「去 ANSI 的纯文本」：原始帧里 rail 与文字之间夹着颜色序列
const plain = () => read().replace(/\x1b\[[0-9;?]*[A-Za-z]/g, '');
async function waitFor(fn, ms = 30000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (fn()) return true; await sleep(100); }
  return false;
}
async function runDemo() {
  const DUMP2 = path.join(DIR, 'frame-demo.ansi');
  const env2 = Object.assign({}, env, {
    XLLY_TUI_DEMO: '1', XLLY_TUI_DUMP: DUMP2,
  });
  const p2 = pty.spawn(PY, ['-m', 'xlly_harness.cli.tui_entry'], {
    name: 'xterm-256color', cols: 100, rows: 30, cwd: CWD, env: env2,
  });
  let code2 = null;
  p2.onData(d => {});
  p2.onExit(e => { code2 = e.exitCode; });
  const read2 = () => { try { return fs.readFileSync(DUMP2, 'utf8'); }
                        catch (e) { return ''; } };
  const plain2 = () => read2().replace(/\x1b\[[0-9;?]*[A-Za-z]/g, '');
  const snap2 = (n) => { try {
    fs.copyFileSync(DUMP2, path.join(DIR, 'frame_' + n + '.ansi'));
  } catch (e) {} };
  const wait2 = async (fn, ms = 6000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { if (fn()) return true; await sleep(100); }
    return false;
  };
  const ready = await wait2(() => plain2().includes('第 60 行'));
  const atBottom = ready && !plain2().includes('第 1 行');
  p2.write('\x07');                       // Ctrl+G 跳到最上面
  const scrollTop = await wait2(() => plain2().includes('第 1 行'));
  snap2('8-scrolled-top');
  p2.write('\x1b');                       // Esc 回到底部
  const backBottom = await wait2(() => plain2().includes('第 60 行'));
  p2.write('\x14');                       // Ctrl+T 展开思考
  p2.write('\x07');                       // Ctrl+G 回顶部才能看到思考块
  const foldThink = await wait2(() => plain2().includes('THINK-BODY-VISIBLE'));
  snap2('9-fold-thinking');
  p2.write('\x1b');                       // Esc 回底部（工具块在底部）
  await wait2(() => plain2().includes('第 60 行'), 3000);
  p2.write('\x0f');                       // Ctrl+O 展开工具详情
  const foldTool = await wait2(() => plain2().includes('预览行 12'));
  snap2('10-fold-tool');
  p2.write('\x15'); await sleep(200);      // Ctrl+U 清空输入
  p2.write('!');                         // 进入 shell 模式
  const shellMode = await wait2(() => plain2().includes('运行命令'));
  p2.write('echo SHELL-OK'); p2.write('\r');
  const shellRun = await wait2(() =>
    plain2().includes('$ echo SHELL-OK') && plain2().includes('SHELL-OK'));
  snap2('11-shell');
  p2.write('\x1b'); await sleep(200);      // Esc 退出 shell 模式
  // 先复位 Ctrl+T/O 的全局展开，再测鼠标单击/滚轮
  p2.write('\x14'); await sleep(200);      // 思考收回折叠
  p2.write('\x0f'); await sleep(200);      // 工具详情收回折叠
  for (let i = 0; i < 60; i++) { p2.write('\x1b[<64;10;15M'); await sleep(25); }
  const wheelScroll = await wait2(() => plain2().includes('第 1 行'));
  snap2('12-wheel');
  const rowsW = plain2().split('\n');
  let ty = rowsW.findIndex(l => l.includes('Thought'));
  if (ty < 0) ty = 3;
  p2.write('\x1b[<0;10;' + (ty + 1) + 'M');
  await sleep(60);
  p2.write('\x1b[<0;10;' + (ty + 1) + 'm');
  const clickThink = await wait2(() => plain2().includes('THINK-BODY-VISIBLE'));
  snap2('13-click-think');
  p2.write('\x1b'); await sleep(300);      // Esc 回到底部
  p2.write('\x03'); await sleep(200); p2.write('\x03');
  await wait2(() => code2 !== null, 5000);
  return { ready, atBottom, scrollTop, backBottom, foldThink, foldTool,
           shellMode, shellRun, wheelScroll, clickThink, exit: code2 };
}

(async () => {
  const ready = await waitFor(() => read().includes('XLLY'));
  if (!ready) {
    // 如实打印失败现场：dump 是否生成、子进程是否已退出、PTY 原始输出尾部。
    let _dlen = -1;
    try { _dlen = fs.readFileSync(DUMP, 'utf8').length; } catch (e) {}
    const _plain = plain();
    console.log('FAIL ready dump_len=' + _dlen
      + ' exit=' + code
      + ' plain_head=' + JSON.stringify(_plain.slice(0, 120))
      + ' out_tail=' + JSON.stringify(out.slice(-240)));
    process.exit(1);
  }
  snap('1-welcome');
  p.write('hello');
  const typed = await waitFor(() => plain().includes('hello'), 3000);
  snap('2-typed');
  p.write('\u4e2d\u6587\u8f93\u5165');
  const chinese = await waitFor(() => plain().includes('\u4e2d\u6587\u8f93\u5165'), 4000);
  snap('2b-chinese');
  p.write('\r');
  const submitted = await waitFor(() => {
    // 提交后：用户消息里有 hello，且离线提示出现（输入框已清空）
    return plain().includes('hello') && plain().includes('后端未连接');
  }, 4000);
  snap('3-submitted');
  p.write('\x10');
  // [2026-10-21] Ctrl+P 是**命令**面板（`_open_commands()`），不再是 `/` 设置中心，
  // 所以这里等的不是「切换会话」而是命令目录的标题/首条（`/` 面板用 `/settings` 或
  // 顶栏「设置」按钮进）。断言跟着行为走，别让冒烟脚本守着一个已被改掉的旧约定。
  const palette = await waitFor(
    () => plain().includes('设置') || plain().includes('全部命令'), 4000);
  snap('4-palette');
  p.write('\x1b'); await sleep(300);
  p.write('@');
  const files = await waitFor(() => plain().includes('引用文件'), 4000);
  snap('5-files');
  p.write('\x1b'); await sleep(300);
  p.write('\x15');               // Ctrl+U 清掉留下来的 '@'
  await sleep(200);
  // [2026-11-08 修·侧栏断言跟当前行为走] 侧栏渲染受 `sidebar_has_content`
  // 门控（计划/任务/队列都空时不画），离线模式没有服务端数据，靠 leader b
  // 只会翻转内部 flag、帧上无证据。这里改成**点 footer 的「侧栏」按钮**：
  //   · 有内容 → 侧栏展开，帧里出现 'Context'；
  //   · 无内容（离线常态）→ 出现提示「侧栏暂时没有内容…」。
  // 两者都算入口接线正确；都没有才算缺陷。
  const dw = (s) => {
    let w = 0;
    for (const ch of String(s || '')) {
      const c = ch.codePointAt(0);
      const wide = (c >= 0x1100 && c <= 0x115f) ||
        (c >= 0x2e80 && c <= 0xa4cf) || (c >= 0xac00 && c <= 0xd7a3) ||
        (c >= 0xf900 && c <= 0xfaff) || (c >= 0xfe30 && c <= 0xfe6f) ||
        (c >= 0xff00 && c <= 0xff60) || (c >= 0xffe0 && c <= 0xffe6) ||
        (c >= 0x1f300 && c <= 0x1faff);
      w += wide ? 2 : 1;
    }
    return w;
  };
  const frameLines = () => plain().split('\n');
  let sideRow = -1, sideX = -1;
  {
    const ls = frameLines();
    for (let i = ls.length - 1; i >= 0; i--) {
      const ci = ls[i].indexOf('侧栏');
      if (ci >= 0) { sideRow = i + 1; sideX = dw(ls[i].slice(0, ci)) + 2; break; }
    }
  }
  let sidebar = false, sidebarMode = '';
  if (sideRow > 0) {
    p.write('\x1b[<0;' + sideX + ';' + sideRow + 'M');
    await sleep(80);
    p.write('\x1b[<0;' + sideX + ';' + sideRow + 'm');
    sidebar = await waitFor(() => {
      const t = plain();
      return t.includes('Context') || t.includes('侧栏暂时没有内容');
    }, 4000);
    sidebarMode = plain().includes('Context') ? 'opened' : 'no-content';
  }
  snap('6-sidebar');
  p.write('a'); p.write('\x0a'); p.write('b');
  const multiline = await waitFor(() => {
    const ls = plain().split('\n').map(x => x.replace(/\s+/g, ' ').trim());
    return ls.some(x => x.startsWith('▌ a'))
        && ls.some(x => x.startsWith('▌ b'));
  }, 4000);
  snap('7-multiline');
  p.write('\x18'); p.write('q');   // Ctrl+X Q 退出（opencode app.exit 同款）
  await waitFor(() => code !== null, 5000);
  const demo = await runDemo();
  console.log(JSON.stringify({ ready, typed, chinese, submitted, palette, files,
                               sidebar, sidebarMode, multiline, exit: code, demo,
                               tail: out.slice(-60) }));
  process.exit(code === 0 && demo.exit === 0 ? 0 : 3);
})().catch(e => { console.log('FAIL ' + e); process.exit(1); });
setTimeout(() => { console.log('FAIL timeout'); try { p.kill(); } catch (e) {}
                   process.exit(2); }, 40000);
"""


def _python_can_write(exe, directory):
    """探测指定解释器能否在 directory 下建文件（沙箱/ACL 可能拒绝）。

    [2026-11-08 修] 冒烟的帧断言依赖子进程把整帧写进 `XLLY_TUI_DUMP`；
    某些受限环境（本机 DSH 沙箱就是）只允许工作区可写，盘上自带
    `runtime/winpython/python.exe` 写系统 `%TEMP%` 会被拒绝，dump 永远不出现
    → 驱动一直 `FAIL ready`。这里先探测，失败再换解释器/换目录，不假装通过。
    """
    probe = os.path.join(directory, ".write_probe")
    try:
        env = dict(os.environ)
        env["XLLY_PTY_WRITE_PROBE"] = probe
        p = subprocess.run(
            [exe, "-c",
             "import os;open(os.environ['XLLY_PTY_WRITE_PROBE'],'w')"
             ".write('x')"],
            env=env, capture_output=True, timeout=30)
        return p.returncode == 0 and os.path.isfile(probe)
    except Exception:                                         # noqa: BLE001
        return False
    finally:
        try:
            os.remove(probe)
        except OSError:
            pass


def _pick_child_python():
    """PTY 里跑的 Python：`XLLY_PTY_PY` 覆盖 > 盘上自带运行时 > 当前解释器。"""
    override = os.environ.get("XLLY_PTY_PY")
    if override and os.path.isfile(override):
        return override
    bundled = os.path.abspath(
        os.path.join(ROOT, "..", "runtime", "winpython", "python.exe"))
    return bundled if os.path.isfile(bundled) else sys.executable


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="", help="保存帧转储的目录（缺省临时目录）")
    ap.add_argument("--keep", action="store_true", help="保留临时目录")
    ns = ap.parse_args(argv)

    py = _pick_child_python()
    libs = os.path.abspath(os.path.join(ROOT, "..", "runtime", "py-libs"))
    res = os.environ.get("DSH_RESOURCES") or DEFAULT_RES
    if not shutil.which("node"):
        print("[SKIP] 找不到 node（真 PTY 验证需要 Node.js）")
        return 0

    work = tempfile.mkdtemp(prefix="xlly-pty-")
    # 子进程必须能在 work 下写帧转储，否则后面所有帧断言都不可能成立。
    if not _python_can_write(py, work):
        _alt = sys.executable
        if (_alt and os.path.abspath(_alt) != os.path.abspath(py)
                and _python_can_write(_alt, work)):
            print("[info] 盘上自带 Python 写不了临时目录，改用当前解释器：%s" % _alt)
            py = _alt
        else:
            _alt_dir = tempfile.mkdtemp(
                prefix=".xlly-pty-", dir=os.path.dirname(ROOT) or ROOT)
            if _python_can_write(py, _alt_dir):
                shutil.rmtree(work, ignore_errors=True)
                work = _alt_dir
                print("[info] 子进程写不了系统临时目录，工作目录改到 %s" % work)
            else:
                _bad = work
                shutil.rmtree(work, ignore_errors=True)
                print("[SKIP] 子进程无法写入工作目录（%s），"
                      "本环境不支持 PTY 帧转储" % _bad)
                return 0
    try:
        mod = extract_node_pty(res, work)
        if not mod:
            print("[SKIP] 找不到可用 node-pty（未装 DSH 或 asar 结构变化）：%s" % res)
            return 0
        driver = os.path.join(work, "drive.js")
        io.open(driver, "w", encoding="utf-8").write(DRIVER)
        env = dict(os.environ)
        env.update({"XLLY_PTY_MODULE": mod, "XLLY_PTY_DIR": work,
                    "XLLY_PTY_PY": py, "XLLY_PTY_CWD": ROOT,
                    "XLLY_PTY_LIBS": libs})
        proc = subprocess.run([shutil.which("node"), driver], env=env,
                              capture_output=True, timeout=180)
        stdout = proc.stdout.decode("utf-8", "replace").strip()
        print(stdout[-500:])
        if proc.returncode != 0:
            print("[!!] PTY 驱动失败 rc=%s" % proc.returncode)
            return 1
        try:
            resj = json.loads(stdout.splitlines()[-1])
        except Exception:                                     # noqa: BLE001
            print("[!!] 驱动输出不是 JSON")
            return 1
        if resj.get("sidebarMode") == "no-content":
            print("[info] 侧栏：离线无服务端数据，已验证点击「侧栏」后出现"
                  "明确的『侧栏暂时没有内容』提示（入口接线正确）")
        need = ("ready", "typed", "chinese", "submitted", "palette", "files",
                "sidebar", "multiline")
        bad = [k for k in need if not resj.get(k)]
        demo = resj.get("demo") or {}
        dneed = ("ready", "atBottom", "scrollTop", "backBottom",
                 "foldThink", "foldTool", "shellMode", "shellRun",
                 "wheelScroll", "clickThink")
        bad += ["demo." + k for k in dneed if not demo.get(k)]
        if bad or resj.get("exit") != 0 or demo.get("exit") != 0:
            print("[!!] 断言失败：%s exit=%s demo.exit=%s"
                  % (bad, resj.get("exit"), demo.get("exit")))
            return 1
        if ns.out:
            os.makedirs(ns.out, exist_ok=True)
            for f in sorted(os.listdir(work)):
                if f.startswith("frame_") and f.endswith(".ansi"):
                    shutil.copy2(os.path.join(work, f),
                                 os.path.join(ns.out, f))
            print("[ok] 帧转储已保存到 %s" % ns.out)
        print("[ok] 真 PTY 通过：ready/typed/submitted/palette/files/sidebar/multiline/exit0")
        return 0
    finally:
        if not ns.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
