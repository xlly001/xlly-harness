# -*- coding: utf-8 -*-
"""AI 文档契约：AGENTS、索引、生成事实表、三界面/四平台/分布式覆盖。"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import _testpath  # noqa: E402
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def check_list(name, cond, items, fmt=str, sample=5):
    """清单型判定：总数永远进日志；判红全量输出（原来 `[:5]` 会把第 6 条藏掉）。"""
    if not _testpath.emit_list(name, cond, items, fmt, sample):
        FAILS.append(name)


def main():
    agents = ROOT / "AGENTS.md"
    check("AGENTS.md 存在", agents.is_file())
    text = agents.read_text(encoding="utf-8") if agents.is_file() else ""
    check("AGENTS.md <= 12000 字符", len(text) <= 12000, len(text))
    for key in ("三个操控界面", "四个系统", "分布式", "Windows", "Linux",
                "macOS", "Termux", "CLI", "TUI", "WebUI"):
        check("AGENTS 覆盖 " + key, key in text)

    sys.path.insert(0, str(ROOT))
    try:
        from xlly_harness.agent.project_rules import load_rules
        rules, sources = load_rules(str(ROOT))
        names = [s.get("name") for s in sources]
        check("project_rules 能加载 AGENTS.md",
              "AGENTS.md" in names and "项目规则" in rules, names)
    except Exception as e:
        check("project_rules 能加载 AGENTS.md", False, repr(e))

    for rel in ("README.md", "docs/README.md", "docs/guides/AI_FIXER_GUIDE.md",
                "HANDOFF.md", "docs/ai/ARCHITECTURE.md",
                "docs/ai/UIS.md", "docs/ai/PLATFORMS.md",
                "docs/ai/DISTRIBUTED.md", "docs/ai/TOOLS.md",
                "docs/ai/CONFIG.md", "docs/ai/TESTS.md",
                "docs/ai/TUI.md", "docs/ai/FACTS.md", "docs/ai/API.md",
                "docs/ai/NEXT-PHASE.md", "docs/reference/TOOLS-INVENTORY.md"):
        check("文档存在 " + rel, (ROOT / rel).is_file())

    check("HANDOFF.md <= 50KB", (ROOT / "HANDOFF.md").stat().st_size <= 50_000,
          (ROOT / "HANDOFF.md").stat().st_size)

    # 本地 markdown 相对链接：按「文件所在目录」解析，且解析结果必须落在
    # **本仓库根**内（越根即判红）。只查相对路径，不联网。
    # 行内代码与围栏代码块先剥离：正文里讲正则时会出现中括号紧跟圆括号的组合，
    # 那是举例而不是链接（本项目已发生过「示例本身被判成真链接」的翻车）。
    def _links_of(body):
        body = re.sub(r"```.*?```", "", body, flags=re.S)
        body = re.sub(r"`[^`\n]*`", "", body)
        return re.findall(r"\]\(([^)\s]+)\)", body)

    def _resolve(md, target):
        t = target.split("#", 1)[0]
        return (md.parent / t).resolve() if t else None

    def _relative_links(body):
        for target in _links_of(body):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if "|" in target:      # 表格列分隔符造成的误报
                continue
            yield target

    def _inside(p):
        return p == ROOT or ROOT in p.parents

    bad_links = []
    for md in [ROOT / "docs/README.md", ROOT / "AGENTS.md", ROOT / "README.md"]:
        if not md.is_file():
            continue
        for target in _relative_links(md.read_text(encoding="utf-8")):
            p = _resolve(md, target)
            if p is None:
                continue
            if not p.exists():
                bad_links.append("%s -> %s" % (md.name, target))
            elif not _inside(p):
                bad_links.append("%s 越根 -> %s" % (md.name, target))
    check_list("索引/入口无死链、无越根链接", not bad_links, bad_links)

    # 防复发：全仓 markdown 相对链接解析后必须落在本仓库根内。
    # 只判「越根」，不判存在性——存量断链由专门治理线处理，避免本判据越权。
    skip_dirs = {"archive", "node_modules", ".git", "attic", "_attic", "data",
                 "_bak", "backups", "runtime", "dist", "dist_win", ".venv",
                 "venv", "site-packages", "py-libs", "_cleanup", ".workbuddy"}
    skip_prefix = (".xlly-wt-", "xlly-exp-", "xlly-d3core-", "dist")
    escaped = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames
                       if d not in skip_dirs and not d.startswith(skip_prefix)]
        for fn in filenames:
            if not fn.lower().endswith(".md"):
                continue
            md = Path(dirpath) / fn
            try:
                body = md.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for target in _relative_links(body):
                p = _resolve(md, target)
                if p is not None and not _inside(p):
                    escaped.append("%s -> %s"
                                   % (md.relative_to(ROOT).as_posix(), target))
    check_list("全仓 markdown 相对链接不越根", not escaped, escaped)

    # [R136.65] 历史文档（archive/design/handoff）断链：这些目录被上面的
    # skip_dirs 排除，等于「本来就在的断链」长期没有判据。本轮把存量修到 0，
    # 并留下显式基线文件；上限为 0（只降不升），新增断链立即判红。
    HIST_LINK_CAP = 0
    baseline = ROOT / "docs" / "spec-ledger" / "link-baseline.json"
    entries = set()
    if baseline.is_file():
        entries = set(json.loads(baseline.read_text(encoding="utf-8")).get(
            "entries", []))
    dead = set()
    for sub in ("archive", "design", "handoff"):
        base = ROOT / "docs" / sub
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs
                           and not d.startswith(skip_prefix)]
            for fn in filenames:
                if not fn.lower().endswith(".md"):
                    continue
                md = Path(dirpath) / fn
                body = md.read_text(encoding="utf-8", errors="replace")
                for target in _relative_links(body):
                    p = _resolve(md, target)
                    if p is not None and not p.exists():
                        dead.add("%s -> %s"
                                 % (md.relative_to(ROOT).as_posix(), target))
    new_dead = sorted(dead - entries)
    check_list("历史文档断链不新增（显式基线 %d 条，上限 %d）"
               % (len(entries), HIST_LINK_CAP),
               not new_dead and len(entries) <= HIST_LINK_CAP, new_dead)

    # 生成事实表
    r = subprocess.run([sys.executable, str(ROOT / "scripts/gen_ai_docs.py"),
                        "--check"], cwd=str(ROOT), capture_output=True,
                       text=True, timeout=120)
    check("gen_ai_docs --check", r.returncode == 0,
          (r.stdout or r.stderr or "")[-300:])

    facts = (ROOT / "docs/ai/FACTS.md").read_text(encoding="utf-8")
    for key in ("服务端路由", "工具装饰器", "回归套件", "平台适配器",
                "xlly.agents.lang/1", "hello", "handoff"):
        check("FACTS 包含 " + key, key in facts)

    # 文档只能引用 code 中存在的平台
    from xlly_harness.platforms import _REGISTRY
    check("平台注册表=4", set(_REGISTRY) == {"win", "linux", "macos", "termux"},
          sorted(_REGISTRY))
    from xlly_harness.agents_lang import protocol as P
    check("分布式协议 kind=9", len(P.KINDS) == 9, P.KINDS)

    check("run_quick 含 ai_docs_test",
          "ai_docs_test.py" in (ROOT / "tests/run_quick.py").read_text(
              encoding="utf-8", errors="replace"))

    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\nAI 文档契约全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())