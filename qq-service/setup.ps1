$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    & python -m venv (Join-Path $PSScriptRoot '.venv')
    if ($LASTEXITCODE) { throw 'Python environment creation failed.' }
}
$req = Join-Path $PSScriptRoot 'requirements.txt'
if ((Test-Path -LiteralPath $req) -and ((Get-Content -LiteralPath $req | Where-Object { $_ -and ($_ -notmatch '^\s*#') }).Count -gt 0)) {
    & $python -m pip install -r $req
    if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
}
$config = Join-Path (Split-Path -Parent $PSScriptRoot) 'bridge\bridge-config.json'
if (-not (Test-Path -LiteralPath $config)) {
    Copy-Item -LiteralPath ($config.Replace('bridge-config.json', 'bridge-config.example.json')) -Destination $config
}
Write-Output 'Email notice setup complete; existing credentials and data preserved.'
