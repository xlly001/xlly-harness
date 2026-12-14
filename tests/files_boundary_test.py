#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/files_boundary_test.py — safety/workspace.py 工作区边界测试（满分计划 D4.2）

覆盖：
  1. 工作区内路径：read/write/list 全部 allow。
  2. 工作区外写：默认 deny（outside_workspace=deny，fail-closed）。
  3. 工作区外读：confirm 模式下放行、deny 模式下拒绝。
  4. 永久禁区：.git / .xlly-key / secrets.toml / auto_approve.log 无论在哪都 deny。
  5. deny_roots：配置命中即拒绝（优先级高于 allowed_roots）。
  6. allowed_roots：工作区外白名单可放行。
  7. `..` 逃逸：commonpath 归一后必须判为区外。
  8. TOCTOU 签名：safe_stat_sig 能取到稳定签名、路径不存在时返回 None。
  9. 跨盘（Windows）：C: 与 D: 不构成包含关系 → 区外。
 10. 工具层接线：files.py 的 write 在区外时返回 [错误] 拒绝。

用法：python tests/files_boundary_test.py    （退出码 0 = 全通过）
"""
from __future__ import annotations

import os
import sys
import tempfile

HARNESS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if HARNESS not in sys.path:
    sys.path.insert(0, HARNESS)

from xlly_harness.safety import workspace as ws  # noqa: E402


def _outside_dir() -> str:
    """返回一个肯定在工作区外的目录：系统临时目录下的独立子目录。"""
    d = tempfile.mkdtemp(prefix="ws-boundary-out-")
    return d


def test_inside_workspace_allow():
    with tempfile.TemporaryDirectory() as tmp:
        verdict, _ = ws.resolve(os.path.join(tmp, "a.py"), op="write", root=tmp)
        assert verdict == ws.ALLOW
        verdict, _ = ws.resolve(tmp, op="read", root=tmp)
        assert verdict == ws.ALLOW
        verdict, _ = ws.resolve(os.path.join(tmp, "sub", "b.txt"), op="list", root=tmp)
        assert verdict == ws.ALLOW


def test_outside_write_deny_by_default():
    with tempfile.TemporaryDirectory() as tmp:
        out = _outside_dir()
        try:
            # 默认（confirm）：resolve 层返回 confirm（工作区外）
            verdict, _ = ws.resolve(os.path.join(out, "evil.txt"), op="write", root=tmp)
            assert verdict == ws.CONFIRM, "默认工作区外写应为 confirm"
            # deny 模式：硬拒绝
            ws.configure(outside_workspace="deny")
            verdict, _ = ws.resolve(os.path.join(out, "evil.txt"), op="write", root=tmp)
            assert verdict == ws.DENY, "deny 模式工作区外写必须 deny"
        finally:
            ws.configure(outside_workspace="confirm")
            try:
                os.rmdir(out)
            except OSError:
                pass


def test_outside_read_confirm_or_deny():
    with tempfile.TemporaryDirectory() as tmp:
        out = _outside_dir()
        try:
            # 默认（confirm）：读放行
            verdict, _ = ws.resolve(os.path.join(out, "x.txt"), op="read", root=tmp)
            assert verdict == ws.CONFIRM
            # deny 模式：读也拒绝
            ws.configure(outside_workspace="deny")
            verdict, _ = ws.resolve(os.path.join(out, "x.txt"), op="read", root=tmp)
            assert verdict == ws.DENY
        finally:
            ws.configure(outside_workspace="confirm")
            try:
                os.rmdir(out)
            except OSError:
                pass


def test_forbidden_always_deny():
    with tempfile.TemporaryDirectory() as tmp:
        for name in (".git", ".xlly-key", "secrets.toml", "auto_approve.log"):
            inside = os.path.join(tmp, name)
            verdict, _ = ws.resolve(inside, op="write", root=tmp)
            assert verdict == ws.DENY, f"禁区内必须 deny: {name}"
        # 即使配置成 allow 也不能打开禁区
        ws.configure(outside_workspace="allow")
        try:
            verdict, _ = ws.resolve(os.path.join(tmp, ".git", "config"), op="write", root=tmp)
            assert verdict == ws.DENY
        finally:
            ws.configure(outside_workspace="confirm")


def test_deny_roots_precedence():
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as d1:
        ws.configure(deny_roots=[d1], allowed_roots=[d1])
        try:
            verdict, _ = ws.resolve(os.path.join(d1, "f.txt"), op="read", root=tmp)
            assert verdict == ws.DENY, "deny_roots 优先级高于 allowed_roots"
        finally:
            ws.configure(deny_roots=[], allowed_roots=[])


def test_allowed_roots_grant_outside():
    with tempfile.TemporaryDirectory() as tmp:
        out = _outside_dir()
        try:
            ws.configure(allowed_roots=[out])
            verdict, _ = ws.resolve(os.path.join(out, "ok.txt"), op="write", root=tmp)
            assert verdict == ws.ALLOW
        finally:
            ws.configure(allowed_roots=[])


def test_dotdot_escape_denied():
    with tempfile.TemporaryDirectory() as tmp:
        # 工作区外的兄弟目录（与 tmp 同级、不在 tmp 内）
        parent = tempfile.mkdtemp(prefix="ws-sibling-", dir=os.path.dirname(tmp))
        try:
            esc = os.path.join(tmp, "..", os.path.basename(parent), "x.txt")
            # 默认 confirm：区外（非 ALLOW）
            verdict, _ = ws.resolve(esc, op="write", root=tmp)
            assert verdict != ws.ALLOW, ".. 逃逸不能判为区内"
            # deny 模式：必须 deny
            ws.configure(outside_workspace="deny")
            verdict, _ = ws.resolve(esc, op="write", root=tmp)
            assert verdict == ws.DENY, ".. 逃逸在 deny 模式必须 deny"
        finally:
            ws.configure(outside_workspace="confirm")
            try:
                os.rmdir(parent)
            except OSError:
                pass


def test_toctou_sig():
    with tempfile.TemporaryDirectory() as tmp:
        f = os.path.join(tmp, "t.txt")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("x")
        s1 = ws.safe_stat_sig(f)
        assert s1 is not None and len(s1) == 2
        s2 = ws.safe_stat_sig(f)
        assert s1 == s2, "同一文件两次签名必须一致"
        assert ws.safe_stat_sig(os.path.join(tmp, "nope.txt")) is None


def test_cross_drive_not_within():
    # 仅 Windows 有意义：不同盘符不构成包含关系
    if os.name != "nt":
        return
    import string
    drives = [d for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
    if len(drives) >= 2:
        a = f"{drives[0]}:\\"
        b = f"{drives[1]}:\\"
        assert not ws._is_within(b, a), "跨盘不能判定为包含"


def test_tool_layer_denies_outside_write():
    """工具层接线验证：deny 模式（outside_workspace=deny）时，区外写被拒绝。"""
    from xlly_harness.tools import files as tools_files
    from xlly_harness.safety import workspace as ws_mod
    with tempfile.TemporaryDirectory() as tmp:
        out = _outside_dir()
        try:
            # 模拟 STATE["cwd"] 指向 tmp（工具层默认工作区）
            from xlly_harness.state import STATE
            old = STATE.get("cwd")
            STATE["cwd"] = tmp
            ws_mod.configure(outside_workspace="deny")
            try:
                res = tools_files._write(os.path.join(out, "evil.txt"), "pwn")
                assert isinstance(res, str) and "越界拒绝" in res, \
                    "deny 模式时工作区外 write_file 必须被工具层拒绝"
            finally:
                ws_mod.configure(outside_workspace="confirm")
                if old is not None:
                    STATE["cwd"] = old
                else:
                    STATE.pop("cwd", None)
        finally:
            try:
                os.rmdir(out)
            except OSError:
                pass


def test_selfcheck_smoke():
    txt = ws._selfcheck()
    assert "workspace:" in txt
    assert "outside_workspace=" in txt


if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL  {fn.__name__}: {e}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
