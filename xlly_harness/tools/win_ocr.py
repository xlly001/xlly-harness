"""Windows 图片文字识别（OCR）。

[2026-10-02 新增 · 第三批] 两条路：

    1) tesseract 命令（若装了，最稳、支持中英混合、可指定语言）
    2) Windows 自带 OCR 引擎（Windows.Media.Ocr，WinRT，不用装任何东西）

先试 1 再退到 2。两条都失败会给出可操作的提示（怎么装 tesseract）。

为什么要 WinRT 这条路：便携版的定位是"插到任意机器就能用"，
目标机大概率没装 tesseract，而 Win10/11 自带 OCR 引擎是免费的。
WinRT 在 PowerShell 5.1 里调用要用 AsTask 包装异步，代码长，但一次写对就够用。
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"

# PowerShell 里把 WinRT 异步转同步的样板（PS 5.1 需要，PS 7 自带 Await）
_AWAIT_LIB = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) {
    $m = $asTaskGeneric.MakeGenericMethod($type)
    $t = $m.Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    $t.Result
}
"""


def _decode(b):
    for enc in ("utf-8", "gbk"):
        try:
            s = b.decode(enc)
            if "\ufffd" not in s:
                return s
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


def _run(cmd, timeout=120):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=False)
        return r.returncode, (_decode(r.stdout or b"") + _decode(r.stderr or b"")).strip()
    except FileNotFoundError:
        return 127, "[命令不存在]"
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _ps(script, timeout=180):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    pre = ("$ProgressPreference='SilentlyContinue';"
           "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;")
    try:
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, shell=False)
        return r.returncode, (_decode(r.stdout or b"") + _decode(r.stderr or b"")).strip()
    except subprocess.TimeoutExpired:
        return 124, "[超时] OCR 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


@tool("win_ocr",
      "识别图片里的文字（Windows）。path 是图片路径；lang 传给 tesseract 用，"
      "默认 chi_sim+eng（装没装中文包会影响结果）。引擎优先 tesseract，"
      "没有就用 Windows 自带 OCR。",
      {"path": {"type": "string"}, "lang": {"type": "string"}},
      ["path"])
def win_ocr(path, lang="chi_sim+eng"):
    p = os.path.abspath(path)
    if not os.path.exists(p):
        return "[错误] 图片不存在：%s" % p

    tess = shutil.which("tesseract")
    if tess:
        rc, out = _run([tess, p, "stdout", "-l", lang or "chi_sim+eng"])
        if rc == 0:
            text = (out or "").strip()
            return "[ok] tesseract 识别结果（%d 字符）：\n%s" % (len(text), text) if text \
                else "[ok] tesseract 没识别到文字"

    # 退到 Windows 自带 OCR
    script = _AWAIT_LIB + r"""
$path = '%s'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { 'ENGINE_UNAVAILABLE' } else {
    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    if ($result.Text) { $result.Text } else { 'NO_TEXT' }
}
""" % p.replace("'", "''")
    rc, out = _ps(script)
    if out == "ENGINE_UNAVAILABLE":
        return ("[错误] 两条 OCR 路径都不可用：没装 tesseract，系统 OCR 也没识别语言包。\n"
                "装 tesseract 的办法：winget install UB-Mannheim.TesseractOCR，"
                "再下载 chi_sim 语言包放进 tessdata 目录。")
    if out == "NO_TEXT":
        return "[ok] 系统 OCR 跑通了，但没识别到文字"
    if rc != 0 or not out:
        return "[错误] 系统 OCR 失败：%s" % (out or "无输出")
    return "[ok] Windows 自带 OCR 结果（%d 字符）：\n%s" % (len(out), out)


@tool("win_print",
      "打印机与打印队列：action=list 列出打印机，queue 看某打印机的任务"
      "（printer 可选，空则看全部），cancel 取消某个任务（printer + job 必填），"
      "pause 暂停打印，resume 恢复，default 设为默认打印机。",
      {"action": {"type": "string"}, "printer": {"type": "string"},
       "job": {"type": "integer"}})
def win_print(action="list", printer="", job=0):
    a = (action or "list").strip().lower()
    if a == "list":
        script = ("Get-Printer | Select-Object Name, DriverName, PortName, PrinterStatus, "
                  "Shared | Format-Table -AutoSize | Out-String -Width 200")
    elif a == "queue":
        sel = ("-PrinterName '%s'" % printer.replace("'", "''")) if printer else ""
        script = ("Get-PrintJob %s -ErrorAction SilentlyContinue | "
                  "Select-Object PrinterName, Id, DocumentName, JobStatus, "
                  "SubmittedTime | Format-Table -AutoSize | Out-String -Width 200" % sel)
    elif a == "cancel":
        if not printer or not job:
            return "[错误] cancel 需要 printer 和 job 参数"
        script = ("Remove-PrintJob -PrinterName '%s' -ID %d; 'cancel sent'"
                  % (printer.replace("'", "''"), int(job)))
    elif a in ("pause", "resume"):
        if not printer:
            return "[错误] %s 需要 printer 参数" % a
        cmd = "Suspend-PrintJob" if a == "pause" else "Resume-PrintJob"
        script = ("Get-PrintJob -PrinterName '%s' | %s; '%s done'"
                  % (printer.replace("'", "''"), cmd, a))
    elif a == "default":
        if not printer:
            return "[错误] default 需要 printer 参数"
        script = ("(New-Object -ComObject WScript.Network).SetDefaultPrinter('%s'); "
                  "'[ok] 已设为默认'" % printer.replace("'", "''"))
    else:
        return "[错误] 未知 action：%s（可用 list/queue/cancel/pause/resume/default）" % action
    rc, out = _ps(script, timeout=90)
    if rc != 0 and "拒绝访问" in out:
        return out + "\n[提示] 打印管理需要管理员权限。"
    return out or "[ok] 没有输出"
