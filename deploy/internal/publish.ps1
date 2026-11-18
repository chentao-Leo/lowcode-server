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
$serverRoot = '/srv/lowcode-csm-internal'
$backend = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$frontend = (Join-Path (Split-Path $backend) 'lowcode')
$sshOptions = @('-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes')

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE." }
}

# 发布环境使用开发已经通过验证的文件，不重新打包或上传。
if ($Environment -eq 'release') {
    Invoke-Checked ssh.exe ($sshOptions + @($server, "bash '$serverRoot/publish-files.sh' '$Side' release"))
    return
}

$version = 'v' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$archive = Join-Path ([IO.Path]::GetTempPath()) "lowcode-$Side-$version.tar.gz"
try {
    if ($Side -eq 'web') {
        Push-Location -LiteralPath $frontend
        try { Invoke-Checked npm.cmd @('run', 'build') }
        finally { Pop-Location }
        Invoke-Checked tar.exe @('-czf', $archive, '-C', (Join-Path $frontend 'dist'), '.')
    } else {
        # 只传 API 运行所需的源码、接口定义和依赖清单，不传 .env 或本机数据。
        Invoke-Checked tar.exe @('-czf', $archive, '-C', $backend, '--exclude=__pycache__', '--exclude=*.pyc', 'lowcode_api', 'docs/openapi.json', 'requirements.lock')
    }
    Invoke-Checked scp.exe ($sshOptions + @($archive, "${server}:/root/"))
    Invoke-Checked ssh.exe ($sshOptions + @($server, "bash '$serverRoot/publish-files.sh' '$Side' dev '$version'"))
}
finally {
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
}
