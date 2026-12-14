# -*- coding: utf-8 -*-
"""启动器菜单统一守卫：八项 + 0 / 三行信息 / 端口三态探测 / 放错位置的文件。

[2026-10-28 新增] 为什么需要这一套
----------------------------------
同一天里出现过两种事故，都是「没人断言菜单长什么样」导致的：

1. 根入口 `启动-Windows.bat` 从「转发给 xlly.bat」被改成**自己实现一套英文菜单**
   （`XLLY console`、`1- Base CLI`、`0- Exit`），而且 4) 依赖 / 6) 自检 / 3) Web
   三项走的是另一套实现 —— 同一块盘上 Windows 有两种菜单、两种 web 语义。
2. `launchers/start-linux.sh` 的 5)/6)/7) 与标准**错位**（5 装 Python、没有
   「列出所有子脚本」），macOS 双击最终也落进这份菜单。

所以本套件钉住「标准菜单」本身：标题、三行信息、七项文案与编号、0) 退出，
以及「端口三态探测脚本在场」。它不看实现细节，只保证四端说的是同一套话。

同时钉住两件与菜单无关但同源的事：
3. `xlly-saas/gateway/probe.py` 必须存在 —— 它丢过一次，而 python
   「打不开脚本」的退出码恰好是 2，batch 又把 errorlevel 2 当成“端口被占用”，
   于是网关明明没起、菜单也报“被其它程序占用”。
4. `.bat/.cmd` 的行尾与编码：`.gitattributes` 声明 `eol=crlf`；纯 ASCII 的
   批处理才不会在 GBK 代码页下被 0x5C 截断。

全程离线、只读文件：不启动任何启动器、不连端口。
运行：python tests/launcher_menu_standard_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

REPO = os.path.dirname(ROOT)          # C:\xlly\xlly-portable
LAUNCHERS = os.path.join(REPO, "launchers")
GATEWAY = os.path.join(REPO, "xlly-saas", "gateway")

FAILS = []

# 标准菜单：标题 / 三行信息 / 八项 + 0。改这里就等于改「标准」，请同步四端。
TITLE = "XLLY 控制台"
INFO_LINES = ("Python:", "目录:", "服务:")
ITEMS = (
    "1) 基础命令行 CLI",
    "2) 全屏 TUI",
    "3) Web 工作台",
    "4) 安装/更新依赖",
    "5) 重启后端服务",
    "6) 跑回归测试",
    "7) 列出所有子脚本",
    "8) 切换模型（云端/本地）",
    "0) 退出",
)


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _menu_text(path, enc):
    return _read_bytes(path).decode(enc, "replace")


def _check_menu(label, path, enc):
    print("\n[%s] %s" % (label, os.path.relpath(path, REPO)))
    if not os.path.isfile(path):
        check("文件存在", False, path)
        return
    txt = _menu_text(path, enc)
    check("标题 %s" % TITLE, TITLE in txt)
    for line in INFO_LINES:
        check("信息行 %s" % line, line in txt)
    for item in ITEMS:
        check("菜单项 %s" % item, item in txt)
    check("指向 probe.py", "probe.py" in txt)


# ══════════════════════════════════════════════════════
# T1 三份「有菜单」的入口必须说同一套话
# ══════════════════════════════════════════════════════
def t1_menus():
    print("\n[T1] 标准菜单：xlly.bat(GBK) / xlly.sh / start-linux.sh")
    _check_menu("T1a", os.path.join(ROOT, "xlly.bat"), "gbk")
    _check_menu("T1b", os.path.join(ROOT, "xlly.sh"), "utf-8")
    _check_menu("T1c", os.path.join(LAUNCHERS, "start-linux.sh"), "utf-8")


# ══════════════════════════════════════════════════════
# T2 根入口只做转发，不许自建第二套菜单
# ══════════════════════════════════════════════════════
def t2_root_delegates():
    print("\n[T2] 启动-Windows.bat 只转发（不自建菜单）")
    path = os.path.join(REPO, "启动-Windows.bat")
    if not os.path.isfile(path):
        check("文件存在", False, path)
        return
    txt = _menu_text(path, "ascii")
    check("调用 xlly.bat", "call xlly.bat" in txt or "xlly.bat %*" in txt)
    check("不再有英文菜单 XLLY console", "XLLY console" not in txt)
    check("不再自建英文项 1- Base CLI", "Base CLI" not in txt)
    check("保留 check 自检", 'goto :check' in txt or "==\"check\"" in txt)


# ══════════════════════════════════════════════════════
# T3 端口三态探测脚本在场 + 语义仍是 0/1/2
# ══════════════════════════════════════════════════════
def t3_probe():
    print("\n[T3] xlly-saas/gateway/probe.py（0=我们的 / 1=未运行 / 2=被占用）")
    path = os.path.join(GATEWAY, "probe.py")
    if not os.path.isfile(path):
        check("文件存在", False, path)
        return
    txt = _read_bytes(path).decode("utf-8", "replace")
    # 契约：0=我们的服务 / 1=无人监听 / 2=被别人的程序占用 / 3=用法错误
    check("退出码 0 分支（我们）", "return 0" in txt)
    check("退出码 1 分支（无人监听）", "return 1" in txt)
    check("退出码 2 分支（被占用）", "return 2" in txt or "else 2" in txt)
    check("退出码 3 分支（用法错误）", "return 3" in txt)
    check("文档写明 0/1/2 语义",
          "端口无人监听" in txt and "端口被占用" in txt)
    # 菜单侧必须做「文件不存在」守卫，否则错误码 2 又会冒充“被占用”
    bat = _menu_text(os.path.join(ROOT, "xlly.bat"), "gbk")
    check("xlly.bat 有 probe 存在性守卫",
          'if not exist "%PROBE%"' in bat or "probe_missing" in bat)
    check("xlly.bat 不再内联写死 probe 路径两次",
          bat.count('gateway\\probe.py" "http') <= 1)


# ══════════════════════════════════════════════════════
# T4 saas 网关入口三件套在场（start.sh / start-windows.bat / dist）
# ══════════════════════════════════════════════════════
def t4_gateway_entries():
    print("\n[T4] saas 网关入口：start.sh / start-windows.bat / dist 产物")
    sh = os.path.join(GATEWAY, "start.sh")
    bat = os.path.join(GATEWAY, "start-windows.bat")
    for path in (sh, bat):
        check("存在 %s" % os.path.basename(path), os.path.isfile(path))
    if os.path.isfile(sh):
        raw = _read_bytes(sh)
        check("start.sh 无 BOM", not raw.startswith(b"\xef\xbb\xbf"))
        check("start.sh shebang 首字节 #!",
              raw.startswith(b"#!") and b"bash" in raw.split(b"\n")[0])
        txt = raw.decode("utf-8", "replace")
        check("start.sh 支持 --print-bin", "--print-bin" in txt)
        check("start.sh 支持 XLLY_NO_BROWSER", "XLLY_NO_BROWSER" in txt)
        check("start.sh 有备用端口退避", "8790" in txt)
        check("start.sh 带 ./ 前缀（POSIX 不查当前目录）", './xlly-gateway' in txt)
    if os.path.isfile(bat):
        raw = _read_bytes(bat)
        try:
            txt = raw.decode("gbk")
            gbk_ok = True
        except UnicodeDecodeError:
            txt, gbk_ok = raw.decode("gbk", "replace"), False
        check("start-windows.bat 可按 GBK 解码（CMD 按代码页解析）", gbk_ok)
        check("start-windows.bat 提示缺二进制时给构建办法",
              "go build" in txt or "build-all.cmd" in txt)
        check("start-windows.bat 用盘上 exe", "xlly-gateway.exe" in txt)
    dist = os.path.join(GATEWAY, "dist")
    names = ("xlly-gateway-linux-amd64", "xlly-gateway-linux-arm64",
             "xlly-gateway-darwin-amd64", "xlly-gateway-darwin-arm64")
    if os.path.isdir(dist):
        for n in names:
            check("dist/%s" % n, os.path.isfile(os.path.join(dist, n)))
    else:
        print("  [..] dist/ 不存在（未打包的检出：跳过跨平台二进制检查）")


# ══════════════════════════════════════════════════════
# T5 批处理的行尾与编码（.gitattributes 声明 eol=crlf）
# ══════════════════════════════════════════════════════
def t5_batch_hygiene():
    print("\n[T5] .bat/.cmd：LF 混入 / 非 ASCII 字节")
    pure_ascii = [
        os.path.join(REPO, "启动-Windows.bat"),
        os.path.join(LAUNCHERS, "start-windows.bat"),
        os.path.join(LAUNCHERS, "xlly.cmd"),
        os.path.join(LAUNCHERS, "xlly-web.cmd"),
        os.path.join(LAUNCHERS, "xlly-tui.cmd"),
        # [2026-11-09] xlly_tui.bat 文件头声明「故意纯 ASCII」，一并钉住
        os.path.join(ROOT, "xlly_tui.bat"),
        # saas 侧：build-all.cmd 已重写成纯 ASCII（原文件中文被双重编码损坏过）
        os.path.join(GATEWAY, "build-all.cmd"),
    ]
    gbk_bats = [
        os.path.join(ROOT, "xlly.bat"),
        os.path.join(ROOT, "xlly_web.bat"),
        os.path.join(ROOT, "xlly_deps.bat"),
        os.path.join(ROOT, "run_tests.bat"),
        # [2026-11-09] 注意：entry/run_wui_windows.bat 是 UTF-8（配 chcp 65001），
        # 不在 GBK 清单里；改文件前先确认原编码，禁止整文件转码。
        # xlly-saas 自己的批处理走 GBK（中文注释，项目约定），不是 ASCII
        os.path.join(GATEWAY, "start-windows.bat"),
    ]
    for path in pure_ascii:
        if not os.path.isfile(path):
            check("存在 %s" % os.path.basename(path), False, path)
            continue
        raw = _read_bytes(path)
        name = os.path.basename(path)
        bad = [b for b in raw if b > 127]
        check("%s 纯 ASCII" % name, not bad, "非 ASCII 字节 %d 个" % len(bad))
        check("%s CRLF" % name, raw.count(b"\r\n") > 0
              and b"\n" not in raw.replace(b"\r\n", b""))
    for path in gbk_bats:
        if not os.path.isfile(path):
            print("  [..] 跳过（不存在）：%s" % os.path.basename(path))
            continue
        raw = _read_bytes(path)
        name = os.path.basename(path)
        check("%s CRLF" % name, raw.count(b"\r\n") > 0
              and b"\n" not in raw.replace(b"\r\n", b""))
        try:
            raw.decode("gbk")
            ok = True
        except UnicodeDecodeError:
            ok = False
        check("%s 可按 GBK 解码" % name, ok)


# ══════════════════════════════════════════════════════
# T6 四端入口清单一致（2026-11-09 新增）
# ══════════════════════════════════════════════════════
# 为什么需要：各处启动器是分批补的，出现过「注释写了便携优先、代码却把
# runtime\winpython 排在最后」「entry 脚本只认系统 Python，盘上运行时形同虚设」
# 「sh 转发时 $ARGS 不加引号，带空格的参数被拆开」等单端漏改。
# 这里只读文本（不执行任何入口），钉住四端共用的契约。
FOUR_ROOTS = (
    ("windows", os.path.join(REPO, "启动-Windows.bat")),
    ("linux", os.path.join(REPO, "启动-Linux.sh")),
    ("macos", os.path.join(REPO, "启动-macOS.command")),
    ("termux", os.path.join(REPO, "启动-Termux.sh")),
)
FOUR_ENTRIES = (
    ("windows", os.path.join(REPO, "entry", "run_windows.bat")),
    ("linux", os.path.join(REPO, "entry", "run_linux.sh")),
    ("macos", os.path.join(REPO, "entry", "run_macos.command")),
    ("termux", os.path.join(REPO, "entry", "run_termux.sh")),
)
# 盘里有两份 entry（根目录一份、xlly-harness 下一份），两份都得守同一套规则
HARNESS_ENTRIES = (
    ("h-windows", os.path.join(ROOT, "entry", "run_windows.bat")),
    ("h-linux", os.path.join(ROOT, "entry", "run_linux.sh")),
    ("h-macos", os.path.join(ROOT, "entry", "run_macos.command")),
    ("h-termux", os.path.join(ROOT, "entry", "run_termux.sh")),
)


def _text(path, enc="utf-8"):
    return _read_bytes(path).decode(enc, "replace")


def _idx(txt, token):
    return txt.find(token)


def t6_four_end():
    print("\n[T6] 四端入口清单 / 解释器顺序 / 参数透传")
    roots = dict(FOUR_ROOTS)
    entries = dict(FOUR_ENTRIES)
    for label, path in FOUR_ROOTS + FOUR_ENTRIES + HARNESS_ENTRIES:
        check("入口存在 %s" % os.path.relpath(path, REPO), os.path.isfile(path))

    # 1) 根入口把参数原样转给引擎（Windows 用 %*，POSIX 用 "$@"）
    win_root = _text(roots["windows"], "ascii")
    check("Windows 根入口透传 %*", "%*" in win_root)
    check("Windows 根入口转到 xlly.bat", "xlly.bat" in win_root)
    for label in ("linux", "macos", "termux"):
        txt = _text(roots[label])
        check("%s 根入口透传 \"$@\"" % label, '"$@"' in txt)
    # [2026-11-12 修·真缺陷] macOS 根入口此前转给 `启动-Linux.sh`，等于在 macOS 上
    # 跑 Linux 智能菜单（findmnt 探测 / apt 安装建议 / runtime/linux 解释器顺序 /
    # ~/.local 的 .desktop 图标 / check-linux.sh 诊断 全是 Linux 专有）。
    # 现改为各平台走各自的实现：macOS -> start-macos.sh，且不得再引用 Linux 入口。
    check("Linux 根入口走 start-linux.sh",
          "start-linux.sh" in _text(roots["linux"]))
    mac_root = _text(roots["macos"])
    # 注释里保留历史说明（「此前转给 启动-Linux.sh」）是允许的；这里只判可执行行，
    # 与 tools/version_probe.py 的目标扫描同口径（先剥注释再判引用）。
    mac_code = "\n".join(l for l in mac_root.splitlines()
                         if not l.lstrip().startswith("#"))
    check("macOS 根入口走 start-macos.sh", "start-macos.sh" in mac_code)
    check("macOS 根入口不再借用 Linux 入口", "启动-Linux.sh" not in mac_code)
    check("Termux 直达 xlly-harness/xlly.sh",
          "xlly-harness/xlly.sh" in _text(roots["termux"]))
    check("start-linux.sh 支持 --version（与 Windows 根入口对齐）",
          "--version" in _text(os.path.join(LAUNCHERS, "start-linux.sh")))

    # 2) 四个 entry 脚本都走同一个 boot/bootstrap.py 且透传参数
    for label, path in FOUR_ENTRIES + HARNESS_ENTRIES:
        txt = _text(path, "ascii" if path.endswith(".bat") else "utf-8")
        norm = txt.replace("\\", "/")   # Windows 侧写的是 boot\bootstrap.py
        check("entry/%s 走 boot/bootstrap.py" % label,
              "boot/bootstrap.py" in norm)
        check("entry/%s 透传参数" % label,
              "%*" in txt if path.endswith(".bat") else '"$@"' in txt)

    # 3) 便携运行时优先（盘上 runtime 必须先于系统 Python 出现）
    pairs = (
        ("entry/run_windows.bat", "runtime\\winpython\\python.exe", "where python"),
        ("entry/run_wui_windows.bat", "runtime\\winpython\\python.exe", "where python"),
        ("entry/run_linux.sh", "runtime/linux/bin/python3", "python3 python3.13"),
        ("entry/run_macos.command", "runtime/macos/bin/python3", "python3; do"),
        ("xlly-harness/entry/run_linux.sh", "runtime/linux/bin/python3", "python3 python3.13"),
        ("xlly-harness/entry/run_macos.command", "runtime/macos/bin/python3", "python3; do"),
        ("xlly-harness/entry/run_wui_windows.bat", "runtime\\winpython\\python.exe", "where python"),
    )
    for rel, bundled, system in pairs:
        txt = _text(os.path.join(REPO, rel),
                    "ascii" if rel.endswith(".bat") else "utf-8")
        i, j = _idx(txt, bundled), _idx(txt, system)
        check("%s 便携运行时优先" % rel, i >= 0 and j >= 0 and i < j,
              "bundled@%d system@%d" % (i, j))

    # 4) launchers/xlly.sh 不再用未加引号的 $ARGS（会把带空格参数拆开）
    sh = _text(os.path.join(LAUNCHERS, "xlly.sh"))
    check("launchers/xlly.sh 不再展开 $ARGS", "$ARGS" not in sh)
    check("launchers/xlly.sh 用 \"$@\" 转发", '"$@"' in sh)
    check("launchers/xlly.sh 有 bash 时用 bash", "exec bash" in sh)

    # 5) xlly_tui.bat 与 xlly.bat 同口径（依赖目录 / 数据根 / 参数 / 退出码）
    tui = _text(os.path.join(ROOT, "xlly_tui.bat"), "ascii")
    for token, why in (
        ("..\\runtime\\py-libs", "依赖目录在盘根"),
        ("..\\runtime\\winpython\\python.exe", "便携运行时在盘根"),
        ("XLLY_DATA", "数据根钉在盘内"),
        ("%*", "参数透传"),
        ("exit /b %RC%", "退出码不再吞掉"),
    ):
        check("xlly_tui.bat：%s" % why, token in tui)

    # 6) 网关 web-off.sh 不再硬编码 $HOME
    off = _text(os.path.join(GATEWAY, "web-off.sh"))
    check("web-off.sh 不硬编码 $HOME/xlly-saas/gateway",
          "$HOME/xlly-saas/gateway" not in off)


def main():
    if not (os.path.isdir(LAUNCHERS)
            and os.path.isfile(os.path.join(REPO, "启动-Windows.bat"))
            and os.path.isdir(GATEWAY)):
        print("[skip-env] 缺少父级便携根布局（独立仓库 checkout）")
        return 0
    t1_menus()
    t2_root_delegates()
    t3_probe()
    t4_gateway_entries()
    t5_batch_hygiene()
    t6_four_end()
    print("\n" + "=" * 56)
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("启动器菜单统一检查全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
