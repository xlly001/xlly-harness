# -*- coding: utf-8 -*-
"""敏感文件权限收口：Windows 必须落到 ACL，不能只靠 os.chmod。

背景（0.34 A.4 验收漏项）：`os.chmod(..., 0o600)` 在 Windows 上只动只读位，
600 等于没设 —— 文件仍继承目录的 `BUILTIN\\Users:(I)(RX)`，同机任何账户都能读密钥。
本测试钉住三件事：
1. `secure_file()` 在真机上返回 ok；
2. 落盘后**没有继承权限项**（Windows 用 icacls 复核；POSIX 用 mode 复核）；
3. `_write_file(path, chmod=0o600)` 这条真实写入路径走的是同一套收口。
"""
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from xlly_harness.platforms import get_platform_adapter  # noqa: E402
from xlly_harness import config_loader  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _acl_text(path):
    p = subprocess.run(["icacls", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return p.stdout.decode("mbcs", "replace")


def _perm_text(text):
    """去掉完整性标签行：`Mandatory Label\\...:(I)(NW)` 是标签，不是权限项。"""
    return "\n".join(ln for ln in text.splitlines() if "Mandatory Label" not in ln)


def main():
    ad = get_platform_adapter()
    print("[*] 平台: %s" % ad.name)
    tmp = tempfile.mkdtemp(prefix="xlly-secperm-")
    f1 = os.path.join(tmp, "secrets.toml")
    f2 = os.path.join(tmp, "written.toml")
    try:
        with open(f1, "w", encoding="utf-8") as f:
            f.write('[openai]\napi_key = "fake"\n')

        ok, detail = ad.secure_file(f1)
        check("secure_file 返回 ok", ok, detail)
        print("      依据: %s" % detail)

        if os.name == "nt":
            text = _perm_text(_acl_text(f1))
            check("没有继承权限项 (I)", "(I)" not in text, text.strip())
            user = (os.environ.get("USERNAME") or "").strip()
            check("当前用户在 ACL 里", user.lower() in text.lower(), text.strip())
            check("不再有 BUILTIN\\Users 直授", "BUILTIN\\Users" not in text, text.strip())
        else:
            mode = os.stat(f1).st_mode & 0o777
            check("权限位为 600", mode == 0o600, oct(mode))

        # 真实写入路径：_write_file 带 chmod=0o600
        wrote = config_loader._write_file(f2, '[openai]\napi_key = "fake2"\n', chmod=0o600)
        check("_write_file 写入成功", wrote is True)
        if os.name == "nt":
            text2 = _perm_text(_acl_text(f2))
            check("_write_file 落盘后也无继承项", "(I)" not in text2, text2.strip())
        else:
            mode2 = os.stat(f2).st_mode & 0o777
            check("_write_file 落盘后权限 600", mode2 == 0o600, oct(mode2))

        # 非 600 的 mode 不应被误伤成 ACL 收口（普通 644 仍走 chmod 语义）
        if os.name != "nt":
            f3 = os.path.join(tmp, "plain.txt")
            with open(f3, "w", encoding="utf-8") as f:
                f.write("x")
            config_loader._apply_mode(f3, 0o644)
            check("普通 644 不被收口", (os.stat(f3).st_mode & 0o777) == 0o644)

        # [0.34 A.4] 不许假绿：卷不支持 ACL（FAT32/exFAT）时必须**如实报失败**。
        # 实测 E:（U 盘）是 FAT32，icacls 设完仍返回 0，但文件是「无 DACL、
        # 所有用户完全控制」。只看返回码就会把这种情况报成已收口。
        if os.name == "nt":
            repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            vol = None
            try:
                vol = tempfile.mkdtemp(prefix="xlly-volprobe-", dir=repo)
                fv = os.path.join(vol, "probe.toml")
                with open(fv, "w", encoding="utf-8") as f:
                    f.write("x")
                ok_v, why_v = ad.secure_file(fv)
                text_v = _acl_text(fv)
                no_dacl = ("未设置任何权限" in text_v) or ("no permissions are set" in text_v.lower())
                check("结论与卷的真实能力一致", bool(ok_v) != no_dacl,
                      "ok=%s 无DACL=%s %s" % (ok_v, no_dacl, why_v))
                if no_dacl:
                    print("      [i] 仓库所在卷不支持 ACL（FAT32/exFAT），已按「如实报失败」处理")
            finally:
                if vol:
                    shutil.rmtree(vol, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n敏感文件权限测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
