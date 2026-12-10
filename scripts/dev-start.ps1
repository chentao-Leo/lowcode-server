<#
.SYNOPSIS
    lowcode-server 本地联调一键启动脚本（加载 .env -> 校验 SQLite 与配置 -> 启动 uvicorn）。
.PARAMETER CheckOnly
    仅执行只读校验（python -m lowcode_api.cli check），不启动 uvicorn。
.PARAMETER Reload
    开发热重载模式（uvicorn --reload）。
.PARAMETER EnvFile
    指定本地环境文件路径，默认为仓库根目录 .env（已被 .gitignore 忽略）。
#>
[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$Reload,
    [string]$EnvFile = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($EnvFile)) {
    $EnvFile = Join-Path $RepoRoot ".env"
}
$TemplateFile = Join-Path $RepoRoot ".env.local.example"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    throw "未找到本地虚拟环境：$VenvPython。请先创建 .venv 并安装 requirements.lock。"
}

function New-RandomSecretHex {
    param([int]$Bytes = 48)
    $buf = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($buf)
    } finally {
        $rng.Dispose()
    }
    return ([System.BitConverter]::ToString($buf) -replace "-", "").ToLowerInvariant()
}

function Write-Utf8LfLines {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][AllowEmptyString()][string[]]$Lines
    )
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $normalized = foreach ($item in $Lines) {
        if ($null -eq $item) { "" } else { $item.TrimEnd("`r") }
    }
    $content = ([string]::Join("`n", @($normalized))) + "`n"
    [System.IO.File]::WriteAllText($Path, $content, $utf8NoBom)
}

# 若 .env 不存在，从模板复制并自动生成本地随机密钥（不触碰任何 Git 跟踪文件）
if (-not (Test-Path -LiteralPath $EnvFile)) {
    if (-not (Test-Path -LiteralPath $TemplateFile)) {
        throw "未找到环境模板文件：$TemplateFile"
    }
    $secret = New-RandomSecretHex -Bytes 48
    $lines = Get-Content -LiteralPath $TemplateFile -Encoding UTF8
    $updated = $false
    $outLines = foreach ($line in $lines) {
        if ($line -match '^\s*LOWCODE_SECRET_KEY\s*=') {
            $updated = $true
            "LOWCODE_SECRET_KEY=$secret"
        } else {
            $line
        }
    }
    if (-not $updated) {
        $outLines += "LOWCODE_SECRET_KEY=$secret"
    }
    Write-Utf8LfLines -Path $EnvFile -Lines @($outLines)
    Write-Host "[lowcode-dev] 已从 .env.local.example 初始化本地配置文件 .env 并生成随机 LOWCODE_SECRET_KEY。"
} else {
    # 若本地已有 CRLF 或 UTF-8 BOM 的 .env，自动规范化为 LF（UTF-8 无 BOM），避免 Git Bash/WSL 读取到 \r
    $rawEnvBytes = [System.IO.File]::ReadAllBytes($EnvFile)
    $hasUtf8Bom = ($rawEnvBytes.Length -ge 3 -and $rawEnvBytes[0] -eq 0xEF -and $rawEnvBytes[1] -eq 0xBB -and $rawEnvBytes[2] -eq 0xBF)
    $rawEnvText = [System.IO.File]::ReadAllText($EnvFile, [System.Text.Encoding]::UTF8)
    if ($hasUtf8Bom -or $rawEnvText.Contains("`r")) {
        $normalizedText = $rawEnvText -replace "`r`n", "`n" -replace "`r", "`n"
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($EnvFile, $normalizedText, $utf8NoBom)
        Write-Host "[lowcode-dev] 检测到本地 .env 含 CRLF 或 UTF-8 BOM，已规范化为 LF（UTF-8 无 BOM）以兼容 Git Bash/WSL。"
    }
}

# 读取 .env 并注入当前进程环境变量
$loadedKeys = @{}
foreach ($rawLine in (Get-Content -LiteralPath $EnvFile -Encoding UTF8)) {
    $line = $rawLine.Trim()
    if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith("#")) {
        continue
    }
    $eqIndex = $line.IndexOf("=")
    if ($eqIndex -lt 1) {
        continue
    }
    $key = $line.Substring(0, $eqIndex).Trim()
    $val = $line.Substring($eqIndex + 1).Trim()
    if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
        if ($val.Length -ge 2) {
            $val = $val.Substring(1, $val.Length - 2)
        }
    }
    [System.Environment]::SetEnvironmentVariable($key, $val, "Process")
    $loadedKeys[$key] = $true
}

# 如果 .env 中 LOWCODE_SECRET_KEY 为空，自动生成并回写到被忽略的 .env
if ([string]::IsNullOrWhiteSpace($env:LOWCODE_SECRET_KEY) -or $env:LOWCODE_SECRET_KEY.Length -lt 32) {
    $secret = New-RandomSecretHex -Bytes 48
    $lines = Get-Content -LiteralPath $EnvFile -Encoding UTF8
    $replaced = $false
    $outLines = foreach ($line in $lines) {
        if ($line -match '^\s*LOWCODE_SECRET_KEY\s*=') {
            $replaced = $true
            "LOWCODE_SECRET_KEY=$secret"
        } else {
            $line
        }
    }
    if (-not $replaced) {
        $outLines += "LOWCODE_SECRET_KEY=$secret"
    }
    Write-Utf8LfLines -Path $EnvFile -Lines @($outLines)
    $env:LOWCODE_SECRET_KEY = $secret
    Write-Host "[lowcode-dev] 已自动补全本地 .env 中的 LOWCODE_SECRET_KEY。"
}

if ([string]::IsNullOrWhiteSpace($env:LOWCODE_DB_ENGINE)) { $env:LOWCODE_DB_ENGINE = "sqlite" }
if ([string]::IsNullOrWhiteSpace($env:LOWCODE_DB_NAME)) { $env:LOWCODE_DB_NAME = ".data/lowcode.sqlite3" }
if ([string]::IsNullOrWhiteSpace($env:LOWCODE_HOST)) { $env:LOWCODE_HOST = "127.0.0.1" }
if ([string]::IsNullOrWhiteSpace($env:LOWCODE_PORT)) { $env:LOWCODE_PORT = "8000" }

Push-Location $RepoRoot
try {
    Write-Host "[lowcode-dev] 校验数据库与接入配置 (python -m lowcode_api.cli check)..."
    & $VenvPython -m lowcode_api.cli check
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    if ($CheckOnly) {
        Write-Host "[lowcode-dev] CheckOnly 完成，未启动服务。"
        exit 0
    }

    $uvicornArgs = @(
        "-m", "uvicorn", "lowcode_api.app:app",
        "--host", $env:LOWCODE_HOST,
        "--port", $env:LOWCODE_PORT,
        "--workers", "1",
        "--no-proxy-headers"
    )
    if ($Reload) {
        $uvicornArgs = @(
            "-m", "uvicorn", "lowcode_api.app:app",
            "--host", $env:LOWCODE_HOST,
            "--port", $env:LOWCODE_PORT,
            "--reload",
            "--no-proxy-headers"
        )
    }

    Write-Host "[lowcode-dev] 启动 lowcode-server: http://$($env:LOWCODE_HOST):$($env:LOWCODE_PORT) (DB=$($env:LOWCODE_DB_NAME), PROJECT_BASE=$($env:LOWCODE_PROJECT_BASE_URL))"
    & $VenvPython @uvicornArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
