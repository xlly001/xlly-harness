# xlly PC helper - zero-install listener for Windows
#
# Design notes (why it is written this way):
#   * Uses System.Net.Sockets.TcpListener + hand-rolled minimal HTTP/1.1.
#     HttpListener would need an admin URL ACL for a LAN prefix; TcpListener
#     does not, so this runs as a normal user.
#   * ALL COMMENTS ARE ASCII ON PURPOSE. This file is meant to run on a
#     Windows box whose ANSI codepage may be GBK/936. Non-ASCII bytes inside
#     a .ps1 without a BOM get misread and can even swallow line breaks.
#     Keeping the source pure ASCII removes that whole failure class.
#   * Requires PowerShell 3.0+ (present on Windows 8/2012 and later).
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File xlly_pc_helper.ps1 -Token <token> [-Port 8787]
#
# Endpoints (all need the token except a bare /ping probe):
#   GET  /ping                         -> liveness (+ details when authed)
#   POST /exec   body = script text    -> run a PowerShell snippet
#   GET  /ls?path=...                  -> list a directory
#   GET  /get?path=...                 -> download a file (raw bytes)
#   POST /put?path=... body = bytes    -> upload a file
#
# SECURITY: with a valid token this executes arbitrary code on this machine.
# Use a long random token and only run it on a network you trust.

param(
    [int]$Port = 8787,
    [string]$Token = "CHANGE_ME",
    [string]$Bind = "0.0.0.0"
)

$ErrorActionPreference = "Stop"

function Write-Resp {
    param($Stream, [int]$Code, [string]$Status, [byte[]]$Body, [string]$CType = "application/json; charset=utf-8")
    $head = "HTTP/1.1 $Code $Status`r`n" +
            "Content-Type: $CType`r`n" +
            "Content-Length: $($Body.Length)`r`n" +
            "Connection: close`r`n`r`n"
    $hb = [System.Text.Encoding]::ASCII.GetBytes($head)
    $Stream.Write($hb, 0, $hb.Length)
    if ($Body.Length -gt 0) { $Stream.Write($Body, 0, $Body.Length) }
    $Stream.Flush()
}

function Json-Err {
    param($Stream, [int]$Code, [string]$Msg)
    $j = @{ ok = $false; error = $Msg } | ConvertTo-Json -Compress
    Write-Resp $Stream $Code "Error" ([System.Text.Encoding]::UTF8.GetBytes($j))
}

function Json-Ok {
    param($Stream, $Obj)
    $j = $Obj | ConvertTo-Json -Compress -Depth 6
    Write-Resp $Stream 200 "OK" ([System.Text.Encoding]::UTF8.GetBytes($j))
}

function Get-QueryValue {
    param([string]$Query, [string]$Key)
    if (-not $Query) { return "" }
    foreach ($kv in ($Query -split "&")) {
        $a = $kv -split "=", 2
        if ($a.Count -eq 2 -and $a[0] -eq $Key) {
            return [System.Uri]::UnescapeDataString($a[1])
        }
    }
    return ""
}

# Read one complete HTTP request (headers + body) from the stream.
function Read-Request {
    param($Stream)
    $buf = New-Object System.Collections.Generic.List[byte]
    $one = New-Object byte[] 1
    while ($true) {
        $n = $Stream.Read($one, 0, 1)
        if ($n -le 0) { break }
        $buf.Add($one[0])
        $len = $buf.Count
        if ($len -ge 4) {
            if ($buf[$len - 4] -eq 13 -and $buf[$len - 3] -eq 10 -and
                $buf[$len - 2] -eq 13 -and $buf[$len - 1] -eq 10) { break }
        }
        if ($len -gt 65536) { break }
    }
    if ($buf.Count -eq 0) { return $null }
    $headText = [System.Text.Encoding]::ASCII.GetString($buf.ToArray())
    $lines = $headText -split "`r`n"
    $parts = $lines[0] -split " "
    if ($parts.Count -lt 2) { return $null }
    $headers = @{}
    for ($i = 1; $i -lt $lines.Count; $i++) {
        $ln = $lines[$i]
        if ([string]::IsNullOrWhiteSpace($ln)) { continue }
        $idx = $ln.IndexOf(":")
        if ($idx -gt 0) {
            $headers[$ln.Substring(0, $idx).Trim().ToLower()] = $ln.Substring($idx + 1).Trim()
        }
    }
    $body = New-Object byte[] 0
    if ($headers.ContainsKey("content-length")) {
        $cl = 0
        [void][int]::TryParse($headers["content-length"], [ref]$cl)
        if ($cl -gt 0) {
            $body = New-Object byte[] $cl
            $got = 0
            while ($got -lt $cl) {
                $n = $Stream.Read($body, $got, $cl - $got)
                if ($n -le 0) { break }
                $got += $n
            }
            if ($got -lt $cl) { $body = $body[0..([Math]::Max(0, $got - 1))] }
        }
    }
    return @{ Method = $parts[0]; Target = $parts[1]; Headers = $headers; Body = $body }
}

function Find-TempDir {
    # $env:TEMP can be empty in some hosted processes, so try a chain.
    foreach ($cand in @($env:TEMP, $env:TMP,
                        [System.IO.Path]::GetTempPath(),
                        $env:USERPROFILE, (Get-Location).Path)) {
        if ($cand -and (Test-Path -LiteralPath $cand)) { return $cand }
    }
    return $null
}

# Run a PowerShell snippet and capture output.
# Written to a temp .ps1 and run with -File so nested quotes survive
# (passing via -Command mangles them).
# The temp file is written WITH a UTF-8 BOM: Windows PowerShell 5.1 decodes
# a BOM-less .ps1 using the ANSI codepage, which corrupts non-ASCII literals.
function Invoke-Snippet {
    param([string]$Code)
    $tmpDir = Find-TempDir
    if (-not $tmpDir) { return @{ ok = $false; out = "no writable temp dir"; code = -1 } }
    $tmp = Join-Path $tmpDir ("xlly_exec_" + [Guid]::NewGuid().ToString("N") + ".ps1")
    try {
        $prelude = "`$ErrorActionPreference='Continue'`r`n" +
                   "[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding(`$false)`r`n" +
                   "`$OutputEncoding=New-Object System.Text.UTF8Encoding(`$false)`r`n"
        [System.IO.File]::WriteAllText($tmp, $prelude + $Code,
            (New-Object System.Text.UTF8Encoding($true)))

        # Align the parent's decoding with the child's UTF-8 output, else
        # non-ASCII output turns into mojibake. Guard both ends: a console-less
        # process reports $null here and assigning $null back throws.
        $prevEnc = $null
        try { $prevEnc = [Console]::OutputEncoding } catch { }
        try {
            try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
            $out = & powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $tmp 2>&1 | Out-String
        } finally {
            if ($null -ne $prevEnc) {
                try { [Console]::OutputEncoding = $prevEnc } catch { }
            }
        }
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = 0 }
        # Cast to int: ConvertTo-Json otherwise emitted "0" as a STRING here,
        # which made the phone's `code == 0` check fail and mislabel success
        # as "non-zero exit". Verified fix - keep the cast.
        $code = [int]$code
        return @{ ok = $true; out = $out; code = $code }
    } catch {
        return @{ ok = $false; out = "$_"; code = -1 }
    } finally {
        try { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue } catch { }
    }
}

function Handle {
    param($Stream, $Req)

    $target = $Req.Target
    $path = $target
    $q = ""
    $qi = $target.IndexOf("?")
    if ($qi -ge 0) {
        $path = $target.Substring(0, $qi)
        $q = $target.Substring($qi + 1)
    }

    $tok = ""
    if ($Req.Headers.ContainsKey("x-xlly-token")) { $tok = $Req.Headers["x-xlly-token"] }
    if (-not $tok) { $tok = Get-QueryValue $q "token" }

    $authed = ($tok -eq $Token)

    # A bare /ping is the discovery probe. It must NOT leak host/user/OS
    # without credentials - only confirm that something is listening.
    if ($path -eq "/ping" -and -not $authed) {
        Json-Ok $Stream @{ ok = $true; auth = $false }
        return
    }
    if (-not $authed) {
        Json-Err $Stream 401 "bad token"
        return
    }

    switch ($path) {
        "/ping" {
            Json-Ok $Stream @{
                ok = $true
                auth = $true
                host = $env:COMPUTERNAME
                user = $env:USERNAME
                ps = $PSVersionTable.PSVersion.ToString()
                os = [System.Environment]::OSVersion.VersionString
                cwd = (Get-Location).Path
                port = $Port
            }
        }
        "/exec" {
            $cmd = [System.Text.Encoding]::UTF8.GetString($Req.Body)
            if ([string]::IsNullOrWhiteSpace($cmd)) { Json-Err $Stream 400 "empty command"; return }
            $r = Invoke-Snippet $cmd
            Json-Ok $Stream @{ ok = $r.ok; out = $r.out; code = [int]$r.code }
        }
        "/ls" {
            $p = Get-QueryValue $q "path"
            if (-not $p) { $p = "." }
            try {
                $items = @()
                Get-ChildItem -LiteralPath $p -Force -ErrorAction Stop | ForEach-Object {
                    $items += @{
                        name = $_.Name
                        dir = [bool]$_.PSIsContainer
                        size = if ($_.PSIsContainer) { 0 } else { $_.Length }
                        mtime = $_.LastWriteTime.ToString("yyyy-MM-dd HH:mm:ss")
                    }
                }
                $resolved = (Resolve-Path -LiteralPath $p).Path
                Json-Ok $Stream @{ ok = $true; path = $resolved; items = $items }
            } catch {
                Json-Err $Stream 404 "$_"
            }
        }
        "/get" {
            $p = Get-QueryValue $q "path"
            if (-not $p) { Json-Err $Stream 400 "need path"; return }
            try {
                $bytes = [System.IO.File]::ReadAllBytes($p)
                Write-Resp $Stream 200 "OK" $bytes "application/octet-stream"
            } catch {
                Json-Err $Stream 404 "$_"
            }
        }
        "/put" {
            $p = Get-QueryValue $q "path"
            if (-not $p) { Json-Err $Stream 400 "need path"; return }
            try {
                $dir = [System.IO.Path]::GetDirectoryName($p)
                if ($dir -and -not (Test-Path -LiteralPath $dir)) {
                    New-Item -ItemType Directory -Force -Path $dir | Out-Null
                }
                [System.IO.File]::WriteAllBytes($p, $Req.Body)
                Json-Ok $Stream @{ ok = $true; path = $p; size = $Req.Body.Length }
            } catch {
                Json-Err $Stream 500 "$_"
            }
        }
        default { Json-Err $Stream 404 "unknown endpoint $path" }
    }
}

# ---------------------------------------------------------------- main loop

$ip = [System.Net.IPAddress]::Any
try { $ip = [System.Net.IPAddress]::Parse($Bind) } catch { }

$listener = New-Object System.Net.Sockets.TcpListener($ip, $Port)
try {
    $listener.Start()
} catch {
    Write-Host "[xlly] cannot listen on ${Bind}:${Port} - $_"
    exit 1
}

$localIps = @()
try {
    $localIps = [System.Net.Dns]::GetHostAddresses([System.Net.Dns]::GetHostName()) |
        Where-Object { $_.AddressFamily -eq 'InterNetwork' } |
        ForEach-Object { $_.IPAddressToString }
} catch { }

Write-Host ""
Write-Host "  =============================================="
Write-Host "   xlly PC helper is running"
Write-Host "  =============================================="
Write-Host "   host   : $env:COMPUTERNAME   user: $env:USERNAME"
Write-Host "   port   : $Port"
Write-Host "   token  : $Token"
Write-Host "   ips    : $($localIps -join ', ')"
Write-Host ""
Write-Host "   From the phone agent:"
Write-Host "     pcrun_ping host=<ip above> port=$Port token=$Token"
Write-Host ""
Write-Host "   Press Ctrl+C to stop."
Write-Host ""

while ($true) {
    try {
        $client = $listener.AcceptTcpClient()
    } catch {
        Start-Sleep -Milliseconds 200
        continue
    }
    try {
        $client.ReceiveTimeout = 20000
        $client.SendTimeout = 20000
        $stream = $client.GetStream()
        $req = Read-Request $stream
        if ($req) { Handle $stream $req }
    } catch {
        # A broken connection must never kill the listener.
    } finally {
        try { $client.Close() } catch { }
    }
}
