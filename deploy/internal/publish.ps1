[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('web', 'api')]
    [string]$Side,

    [ValidateSet('dev', 'release')]
    [string]$Environment = 'dev'
)

$ErrorActionPreference = 'Stop'
$Side = $Side.ToLowerInvariant()
$Environment = $Environment.ToLowerInvariant()
$server = 'root@172.30.1.163'
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE." }
}

# 开发更新使用新版本号；发布环境复用开发镜像。
$version = 'promote'
if ($Environment -eq 'dev') {
    $version = 'v' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
    Push-Location -LiteralPath $workspace
    try {
        if ($Side -eq 'web') {
            Push-Location -LiteralPath (Join-Path $workspace 'lowcode')
            try { Invoke-Checked npm.cmd @('run', 'build') }
            finally { Pop-Location }
        }
        Invoke-Checked wsl.exe @('-d', 'Debian', '--', 'sh', './lowcode-server/deploy/internal/build-image.sh', $Side, $version)
        Invoke-Checked scp.exe @('-o', 'BatchMode=yes', ".\releases\internal-images\lowcode-$Side-$version.tar", "${server}:/root/")
    }
    finally { Pop-Location }
}

# 将固定选项和脚本送给 163 的 Bash，无需安装服务器脚本。
$remote = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'publish-on-163.sh'))
"target='$Side' profile='$Environment' version='$version'`n$remote" |
    & ssh.exe -o BatchMode=yes $server "sed 's/\r$//' | bash -s"
if ($LASTEXITCODE -ne 0) { throw "163 update failed with exit code $LASTEXITCODE. See the output above." }
