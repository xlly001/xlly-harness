# -*- coding: utf-8 -*-
"""加密封包（xlly_locked / xlly_pack）：密码学自检 + 打包往返 + 不装不该装的 + 3.10 兼容。

[2026-10-11 新增] 为什么要有这套：
  「把 Ubuntu 版传到云主机，但不能传明文代码」这件事一旦做错，错法是**静默的** ——
  比如"包看着解开了、实际少文件"，或者"密文里躺着明文"，或者"服务器 python3.10
  根本不认这个语法"。所以这里把每条都钉死。

运行：python tests/locked_pack_test.py
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllylock-")

import xlly_locked as L                     # noqa: E402
import xlly_pack as P                       # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def t1_crypto():
    print("\n[T1] 密码学：RFC 向量 / 边界长度 / 篡改 / 错口令")
    key = bytes(range(32))
    nonce = bytes.fromhex("000000090000004a00000000")
    want = ("10f1e7e4d13b5915500fdd1fa32071c4c7d1f4c733c068030422aa9ac3d46c4e"
            "d2826446079faa0914c2d705d98b02a2b5129cd1de164eb9cbd083e8a2503c4e")
    check("ChaCha20 对得上 RFC 8439 测试向量", L._block(key, 1, nonce).hex() == want)
    bad = []
    for n in (0, 1, 63, 64, 65, 127, 128, 129, 5000):
        msg = bytes((i * 31 + 7) % 256 for i in range(n))
        if L.decrypt_bytes(L.encrypt_bytes(msg, "pw"), "pw") != msg:
            bad.append(n)
    check("0/1/63/64/65/127… 各种长度都往返一致（末块不满 64 字节最容易错）",
          not bad, bad)
    blob = L.encrypt_bytes(b"abc", "pw")
    tampered = bytearray(blob)
    tampered[-1] ^= 1
    try:
        L.decrypt_bytes(bytes(tampered), "pw")
        ok_t = False
    except ValueError:
        ok_t = True
    check("改一个字节 -> 拒绝（HMAC 先验，不给半截垃圾）", ok_t)
    try:
        L.decrypt_bytes(blob, "wrong")
        ok_w = False
    except ValueError:
        ok_w = True
    check("口令错 -> 拒绝", ok_w)


def t2_roundtrip():
    print("\n[T2] 打包往返：文件一个不少、内容逐字节一致")
    tmp = tempfile.mkdtemp(prefix="xllylock-src-")
    try:
        os.makedirs(os.path.join(tmp, "sub"))
        with io.open(os.path.join(tmp, "a.py"), "w", encoding="utf-8") as f:
            f.write("print('甲')\n")
        with io.open(os.path.join(tmp, "sub", "b.txt"), "w", encoding="utf-8") as f:
            f.write("乙" * 50)
        raw = L.tar_bytes(tmp)
        blob = L.encrypt_bytes(raw, "pw")
        out = os.path.join(tmp, "pkg.xllypkg")
        with io.open(out, "wb") as f:
            f.write(blob)
        dest = os.path.join(tmp, "dec")
        L.unpack_bytes(L.decrypt_bytes(blob, "pw"), dest)
        got = sorted(os.path.relpath(os.path.join(r, f), dest)
                     for r, _, fs in os.walk(dest) for f in fs)
        check("文件清单一致", got == ["a.py", os.path.join("sub", "b.txt")], got)
        with io.open(os.path.join(dest, "sub", "b.txt"), encoding="utf-8") as f:
            check("内容逐字节一致", f.read() == "乙" * 50)
        # 密文里不该出现明文片段
        with io.open(out, "rb") as f:
            import re                                   # noqa: F401
            body = f.read()
        leaked = [s for s in (b"print", b"a.py", b"sub", b"\xe4\xb9\x99")
                  if s in body]
        check("密文里没有任何明文片段（含文件内容与文件名）", not leaked, leaked)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t3_exclude_rules():
    print("\n[T3] 该排除的必须排除（runtime/data/.git/缓存/备份）")
    tmp = tempfile.mkdtemp(prefix="xllylock-tree-")
    real_root = P.ROOT
    try:
        for d, fn in (("xlly_harness", "m.py"), ("runtime/linux", "libpython.so"),
                      (".git", "HEAD"), ("data", "history.db"),
                      ("__pycache__", "x.pyc"), ("scripts", "s.py"),
                      ("tests", "t.py")):
            os.makedirs(os.path.join(tmp, d), exist_ok=True)
            with io.open(os.path.join(tmp, d, fn), "w", encoding="utf-8") as f:
                f.write("x")
        with io.open(os.path.join(tmp, "xlly_harness", "a.py.bak-1001"), "w",
                     encoding="utf-8") as f:
            f.write("x")
        with io.open(os.path.join(tmp, "run_tests.sh"), "w", encoding="utf-8") as f:
            f.write("x")
        P.ROOT = tmp                       # 让 stage() 以为仓库根是这个假树
        dest = os.path.join(tmp, "_stage")
        st = P.stage(dest, with_data=False)
        got = sorted(os.path.relpath(os.path.join(r, f), dest).replace("\\", "/")
                     for r, _, fs in os.walk(dest) for f in fs)
        check("代码进包（xlly_harness/scripts/tests + 顶层脚本）",
              "xlly-harness/xlly_harness/m.py" in got and
              "xlly-harness/scripts/s.py" in got and
              "xlly-harness/run_tests.sh" in got, got[:6])
        for bad in ("runtime", ".git", "data/", "__pycache__", ".pyc", ".bak-1001"):
            check("不进包：%s" % bad, not any(bad.strip("/") in g for g in got),
                  [g for g in got if bad.strip("/") in g][:3])
    finally:
        P.ROOT = real_root
        shutil.rmtree(tmp, ignore_errors=True)


def t4_py310_scan():
    print("\n[T4] Python 3.10 兼容：（目标机是 Ubuntu 22.04 的 3.10）")
    scan = os.path.join(ROOT, "scripts", "xlly_py310_scan.py")
    check("体检脚本在", os.path.isfile(scan))
    try:
        p = subprocess.run([sys.executable, scan, "--quiet"], capture_output=True,
                           timeout=300)
        check("xlly_harness/scripts/tests 里没有 3.12-only 的 f-string 写法",
              p.returncode == 0, (p.stdout or b"").decode("utf-8", "replace")[-200:])
    except Exception as e:                                   # noqa: BLE001
        check("体检脚本能跑", False, "%s: %s" % (type(e).__name__, e))


if __name__ == "__main__":
    t1_crypto()
    t2_roundtrip()
    t3_exclude_rules()
    t4_py310_scan()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("加密封包测试全部通过")
    sys.exit(0)
