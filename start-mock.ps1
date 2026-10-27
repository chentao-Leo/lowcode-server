# 显式选择本服务专用的 Mock SQLite；不读取或写入其他项目数据库。
$ErrorActionPreference = 'Stop'
$mockPrevious = @{}
foreach ($mockKey in @('LOWCODE_DEBUG', 'LOWCODE_DB_ENGINE', 'LOWCODE_DB_NAME', 'LOWCODE_DEV_MOCK')) {
    $mockPrevious[$mockKey] = [Environment]::GetEnvironmentVariable($mockKey, 'Process')
}
try {
    $env:LOWCODE_DEBUG = '1'
    $env:LOWCODE_DB_ENGINE = 'sqlite'
    $env:LOWCODE_DB_NAME = Join-Path $PSScriptRoot '.data\mock.sqlite3'
    $env:LOWCODE_DEV_MOCK = '1'
    & (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'manage.py') runmockserver
} finally {
    foreach ($mockKey in $mockPrevious.Keys) {
        [Environment]::SetEnvironmentVariable($mockKey, $mockPrevious[$mockKey], 'Process')
    }
}
