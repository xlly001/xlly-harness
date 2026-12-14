# -*- coding: utf-8 -*-
"""agent 常识库：**基本不会变**的稳定事实。

为什么建它：这一路踩到的坑大多是**同一类稳定事实**（编码/行尾、路径与数据根、原子写与
「失败必须说出口」、子进程引号、git 嵌套仓库、便携 Python 环境……）—— 每换一个会话、
换一个人就要重新踩一遍。把结论收成**可查询**的知识（工具 + CLI + 代码都能取）。

收录标准（**严格**，宁少勿滥）：
  · 只收**基本不会变**的事实：语言/平台/工具链的硬规则；
  · **不收**会漂的东西：版本号、某次实测数字、当前配置值、临时状态（那些归 HANDOFF / 配置本身）；
  · 每条都要**能独立读懂**、可执行（「怎么做」或「别怎么做」）。

取用方式：
  · agent：`common_knowledge` 工具（按关键词/标签查）
  · 人：CLI `/knowledge 关键词`
  · 代码：`from .knowledge import common; common.search("引号")`
  · **刻意不做每轮注入**：那会白白增加每轮 token（性能优先）
"""

#: 每条 = {"id", "topic", "tags", "text"}。id 稳定（可被别处引用），改内容不改 id。
FACTS = (
    # ── 编码与行尾 ─────────────────────────────────────────
    {"id": "enc.bat-gbk-crlf", "topic": "编码", "tags": "bat cmd 批处理 编码 行尾 gbk crlf",
     "text": "Windows 批处理（.bat/.cmd）必须用 **GBK + CRLF** 保存：cmd 按系统代码页解析批处理，"
             "存 UTF-8 会把中文当乱码、甚至把中文当命令执行。"},
    {"id": "enc.py-sh-utf8-lf", "topic": "编码", "tags": "python shell 编码 行尾 utf8 lf bom",
     "text": "`.py` / `.sh` / `.command` 用 **UTF-8 无 BOM + LF**。shebang 脚本带 CRLF 会报"
             "「\\r: command not found」。"},
    {"id": "enc.ps1-ascii", "topic": "编码", "tags": "powershell ps1 编码 ansi 中文 乱码",
     "text": "无 BOM 的 `.ps1`：Windows PowerShell 5.1 按 **ANSI** 读 → 中文注释/字符串会乱码到"
             "**解析失败**。要么保持**纯 ASCII**，要么存成 UTF-8 **带 BOM**。"},
    {"id": "enc.ast-utf8-sig", "topic": "编码", "tags": "ast parse bom utf-8-sig 静态扫描 隐形",
     "text": "`ast.parse()` 对**带 BOM** 的源码会抛 `SyntaxError`。读源码统一用 `utf-8-sig`；"
             "解析失败要**记账**，别静默跳过整个文件（否则审计「看着扫过、其实漏了」）。"},
    {"id": "enc.toml-no-null", "topic": "编码", "tags": "toml null none 序列化 配置",
     "text": "TOML 没有 null：写配置时 `None` 要**跳过不写**（写成字符串 None 是类型篡改）。"
             "用空串表达「未设置」，取用时把空串/None 一律映射成默认。"},
    # ── 路径与数据根 ───────────────────────────────────────
    {"id": "path.use-root-dir", "topic": "路径", "tags": "路径 数据根 root_dir xlly_data home 写死",
     "text": "持久数据一律走 `config.ROOT_DIR`（优先 `XLLY_DATA`）。**不要写死** `~/…`、`/tmp`、`C:\\…`："
             "便携布局下数据在盘内 `data/`，写死会读空库、或把数据写到**别人的机器**上。"},
    {"id": "path.portable-relative", "topic": "路径", "tags": "便携 相对关系 搬家 数据根 推断",
     "text": "便携树靠**相对关系**推断数据根：代码在 `<根>/xlly-harness`，数据根是**同级的** `<根>/data`，"
             "依赖是**同级的** `<根>/runtime/py-libs`。所以**整包一起搬安全，单独搬其中一层会毁掉推断**。"},
    {"id": "path.relpath-cross-drive", "topic": "路径", "tags": "relpath 跨盘 valueerror windows",
     "text": "`os.path.relpath(a, b)` 在**跨盘**（`C:` ↔ `E:`）时抛 `ValueError`。工具/脚本要包一层兜底，"
             "否则「拿别处的文件来跑」就崩。"},
    {"id": "path.no-symlink-fat", "topic": "路径", "tags": "fat32 exfat 符号链接 symlink chmod 权限",
     "text": "U 盘常见的 FAT32/exFAT **不支持符号链接**、也没有 POSIX 权限位：`chmod` / `os.symlink` 无效，"
             "venv 因此不可用（依赖隔离改走 PYTHONPATH）。"},
    {"id": "path.move-dont-delete", "topic": "路径", "tags": "目录 删除 移动 留档 惯例 manifest",
     "text": "整理文件**移动而不是删除**：保留原相对路径 + 写一份 `MANIFEST.tsv`（原路径 / 字节数 / 是否目录），"
             "做到可还原。只有**确认空**的目录才删。"},
    # ── 文件写入与「失败必须说出口」 ────────────────────────
    {"id": "io.atomic-write", "topic": "写入", "tags": "原子写 fsync replace 掉电 半截文件",
     "text": "写持久文件要**原子写**：同目录 `mkstemp` → 写 → `flush` → **`fsync`** → `os.replace`。"
             "缺 fsync 时掉电/拔盘会留下「文件在、内容是空」——读起来就像「本来没有数据」。"},
    {"id": "io.corrupt-quarantine", "topic": "写入", "tags": "坏文件 corrupt 留档 改名 读失败",
     "text": "读到**坏内容**（解析/编码失败）时把文件**改名留档**（`.corrupt-<时间戳>`）而不是丢掉，"
             "并把这次失败**留痕**。否则「坏了」看起来只是「没有数据」。"},
    {"id": "io.never-silent", "topic": "写入", "tags": "静默 吞异常 失败 留痕 note 可审计",
     "text": "失败必须说出口。行为上「吞掉」可以（不改变流程语义），但**必须留痕**"
             "（`quiet.note` / 明确打印）；最坏的是**把失败伪装成空结果**（`except: return []`）："
             "调用方会把「坏掉」读成「没有」。"},
    {"id": "io.two-failure-shapes", "topic": "写入", "tags": "失败形态 返回值 异常 两套口径 提前 return",
     "text": "失败有**两种形态**：抛异常、返回假值（`False` / `(False, why)`）。写调用点要**两种都接**："
             "`if not save(...)` 走的是**提前 return**，不经过 except 分支——只补 except 等于没补。"},
    {"id": "io.return-contract", "topic": "写入", "tags": "返回值 契约 ok why 空串 空列表",
     "text": "写操作返回的「失败值」要有**明确契约**并写进注释（如空串 = 没存上、`None` = 没有该项、"
             "`(ok, why)` 二元组），别让调用方去猜。"},
    # ── 子进程与引号 ───────────────────────────────────────
    {"id": "shell.windows-quoting", "topic": "子进程", "tags": "引号 转义 windows cmd 二次转义 shell",
     "text": "Windows 下经 `cmd` 层会**二次转义**：给子进程的命令字符串要按目标解释器规则转义，"
             "别把给人看的命令直接塞给 `cmd /c`。"},
    {"id": "shell.glob-no-quotes", "topic": "子进程", "tags": "glob 通配符 引号 shell 匹配不到",
     "text": "shell 里通配符**不能加引号**：`./\"$1\"` 这种写法会按字面量匹配、永远找不到文件；"
             "要么不加引号，要么在运行时用工具/API 取真名。"},
    {"id": "shell.no-nested-quotes", "topic": "子进程", "tags": "引号 嵌套 here-string 单行命令 陷阱",
     "text": "别用多层嵌套引号拼一行命令（PowerShell → bash → python 三层）——**极易解析失败、"
             "而且整段都不会执行**。把脚本写成临时文件再执行，是稳的做法。"},
    {"id": "shell.temp-goes-on-disk", "topic": "子进程", "tags": "临时文件 tmp 便携 盘外 原则",
     "text": "便携原则：**连临时文件都不落目标机**。启动脚本会把 `TEMP` / `TMP` / `TMPDIR` 钉到盘内"
             " `runtime/tmp`；写脚本时优先用它，而不是系统临时目录。"},
    {"id": "shell.stdout-encoding", "topic": "子进程", "tags": "stdout 编码 gbk 乱码 原生命令 解码",
     "text": "Windows PowerShell 5.1 把**原生命令的 stdout 按 ANSI 解码** → 中文输出变乱码。"
             "抓输出前先钉 `[Console]::OutputEncoding`（UTF-8），或落文件后按 UTF-8 读。"},
    # ── git ───────────────────────────────────────────────
    {"id": "git.nested-repos", "topic": "git", "tags": "git 嵌套仓库 rev-parse toplevel 多层",
     "text": "同一棵树上可能有**多层嵌套仓库**（如 U 盘根 / 子项目各一个 `.git`）。"
             "`git rev-parse --show-toplevel` 只会停在**最近**那层——要操作最外层就自己向上找。"},
    {"id": "git.quotepath-cjk", "topic": "git", "tags": "git 中文 路径 quotepath 八进制 转义 ls-files",
     "text": "`git ls-files` 默认把非 ASCII 路径输出成**八进制转义**（`core.quotepath=true`），"
             "下游当路径用会报 `Illegal characters in path`。加 `-c core.quotepath=false`。"},
    {"id": "git.mv-keeps-history", "topic": "git", "tags": "git mv 改名 历史 移动文件",
     "text": "移动**已被 git 跟踪**的文件用 `git mv`（而不是「复制 + 删除」），这样历史保留、"
             "`status` 显示为改名。"},
    {"id": "git.eol-and-exec-bit", "topic": "git", "tags": "gitattributes eol lf crlf checkout 执行位",
     "text": "行尾/执行位要靠 `.gitattributes` 与 `git update-index --chmod=+x` 钉住："
             "`core.autocrlf=true` 下 checkout 会把 `.sh` 变成 CRLF，shebang 直接报错。"},
    # ── Python / 便携环境 ───────────────────────────────────
    {"id": "py.portable-embed", "topic": "Python", "tags": "便携 embed pip python pth sys.path py-libs",
     "text": "便携版用的是 **embed Python**（无 pip，`sys.path` 由 `python312._pth` 决定）："
             "依赖要装到盘内 `runtime/py-libs`，`PYTHONPATH` 对 embed 版**无效**。"},
    {"id": "py.stdlib-only", "topic": "Python", "tags": "零依赖 标准库 stdlib 新增依赖 no-new-deps",
     "text": "agent 本体坚持**只用标准库**（有 `no_new_deps_test` 守着）：加第三方依赖要显式评审并进白名单。"},
    {"id": "py.func-local-import", "topic": "Python", "tags": "局部 import unboundlocal 函数内导入 别名",
     "text": "函数里再 `import x` 会把整个函数体的 `x` 变成**局部名** → 别的分支走到它时"
             " `UnboundLocalError`。模块顶部导入，函数内只做别名（`as`）才安全。"},
    {"id": "py.content-vs-transient", "topic": "Python", "tags": "异常 类型 兜底 宽泛 except 内容错误",
     "text": "区分「内容坏了」和「暂时读不到」：内容类错误（解析/编码）可以留档改名；"
             "权限/瞬时 IO 错误改名反而危险，只留痕。"},
    # ── 工具选择（给 agent 自己） ────────────────────────────
    {"id": "tool.use-native-tools", "topic": "工具", "tags": "read grep glob 工具 选择 不要用 shell",
     "text": "读文件用 `read`（不是 `cat`）、找内容用 `grep` 工具（不是 shell grep）、找路径用 `glob`"
             "（不是 `find`）——这样才有行号、可偏移续读、且不被转义坑。"},
    {"id": "tool.timeout-long-ops", "topic": "工具", "tags": "超时 长任务 timeout 重发 拷贝 杀毒",
     "text": "长跑工具（拷贝/杀毒/转录/同步）各有自己的长超时；**超时不要原样重发**这个调用，"
             "先看是不是真的没跑完。"},
    {"id": "tool.write-then-verify", "topic": "工具", "tags": "验证 改名 落盘 校验 读回",
     "text": "写完就**读回校验**（内容/大小/能否解析），别只看调用返回成功——尤其移动/改名这类操作，"
             "不看一眼就不知道有没有生效。"},
    {"id": "tool.measure-before-claim", "topic": "工具", "tags": "实测 度量 数字 报告 先量后改 判据自测",
     "text": "性能/质量结论要**先量后说**：给出数字与口径（改前/改后）；判据还要能**证明自己能检出**"
             "（造个坏样本自测），否则可能是空转的判据。"},
    # ── 跨平台 ─────────────────────────────────────────────
    {"id": "cross.one-entry-per-os", "topic": "跨平台", "tags": "启动 入口 四平台 重复 壳",
     "text": "每个系统**只有一个**启动入口（Windows/Linux/Termux/macOS 各一个），"
             "不要再套一层「统一壳」——壳不产生能力，只多一份要维护、会各自踩坑的东西。"},
    {"id": "cross.temp-var-names", "topic": "跨平台", "tags": "临时目录 temp tmp tmpdir 平台差异",
     "text": "临时目录变量**各平台不同**：Windows 认 `TEMP`/`TMP`，类 Unix 认 `TMPDIR`——"
             "启动脚本要按平台分别钉。"},
    {"id": "cross.gui-double-click", "topic": "跨平台", "tags": "双击 command bat finder 执行位",
     "text": "能双击执行的后缀**按平台不同**：Windows `.bat`/`.cmd`、macOS `.command`、"
             "Linux 看执行位（FAT 盘常丢）→ 双击无效时改用 `bash 文件`。"},
    {"id": "cross.no-gnu-assumptions", "topic": "跨平台", "tags": "sed grep tail 差异 busybox termux",
     "text": "别假设 GNU 全套：Termux/安卓是 busybox 风格，`sed -i`、`date -d`、`find -printf` 等"
             "不一定存在；跨平台脚本只用最朴素的选项。"},
)

#: 主题顺序（给人看时按这个顺序排）
TOPICS = ("编码", "路径", "写入", "子进程", "git", "Python", "工具", "跨平台")


def all_facts():
    """全部条目（按主题顺序、同主题内按 id 稳定排序）。"""
    order = {t: i for i, t in enumerate(TOPICS)}
    return sorted(FACTS, key=lambda f: (order.get(f["topic"], 99), f["id"]))


def get(fid):
    """按 id 取一条（没有返回 None）。"""
    for f in FACTS:
        if f["id"] == fid:
            return f
    return None


def search(query, limit=8):
    """按关键词/标签/主题模糊查（大小写不敏感；多词取「任一命中」并按命中数排序）。

    刻意做得笨：不分词、不建索引——条目就几十条，**简单可解释**比花哨重要。
    """
    q = str(query or "").strip().lower()
    if not q:
        return []
    words = [w for w in q.replace("，", " ").replace(",", " ").split() if w] or [q]
    scored = []
    for f in FACTS:
        hay = ("%s %s %s %s" % (f["id"], f["topic"], f["tags"], f["text"])).lower()
        hits = sum(1 for w in words if w in hay)
        if hits:
            scored.append((hits, f))
    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    return [f for _h, f in scored[:max(1, int(limit))]]


def topics():
    """主题 -> 条数。"""
    out = {}
    for f in FACTS:
        out[f["topic"]] = out.get(f["topic"], 0) + 1
    return out


def render(query=None, limit=8):
    """给人看的纯文本（CLI 用）。不带 query 就按主题列全部。"""
    lines = []
    if query:
        got = search(query, limit=limit)
        if not got:
            return ["常识库里没有匹配「%s」的条目（直接 /knowledge 看全部主题）" % query]
        lines.append("常识库匹配「%s」：%d 条" % (query, len(got)))
        for f in got:
            lines.append("")
            lines.append("· [%s] %s" % (f["topic"], f["id"]))
            lines.append("  " + f["text"])
        return lines
    lines.append("agent 常识库：%d 条稳定事实（基本不会变的东西）" % len(FACTS))
    for t in TOPICS:
        ids = [f["id"] for f in all_facts() if f["topic"] == t]
        if ids:
            lines.append("  %-6s %2d 条：%s" % (t, len(ids), ", ".join(ids)))
    lines.append("")
    lines.append("查一条：/knowledge 引号   ｜   全看：/knowledge all")
    return lines
