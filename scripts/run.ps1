[CmdletBinding()]
param(
    [int]$Port = 8000,
    [string]$Bind = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Read-EnvFile([string]$Path) {
    $map = @{}
    if (Test-Path -LiteralPath $Path) {
        foreach ($line in Get-Content -LiteralPath $Path) {
            $trimmed = $line.Trim()
            if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
            $index = $trimmed.IndexOf("=")
            if ($index -lt 1) { continue }
            $map[$trimmed.Substring(0, $index)] = $trimmed.Substring($index + 1)
        }
    }
    return $map
}

function Find-PgBin {
    $base = Join-Path $env:ProgramFiles "PostgreSQL"
    if (Test-Path -LiteralPath $base) {
        $versions = Get-ChildItem -LiteralPath $base -Directory | Where-Object { $_.Name -match '^\d+$' } | Sort-Object { [int]$_.Name } -Descending
        foreach ($version in $versions) {
            $bin = Join-Path $version.FullName "bin"
            if (Test-Path -LiteralPath (Join-Path $bin "pg_ctl.exe")) { return $bin }
        }
    }
    $command = Get-Command pg_ctl.exe -ErrorAction SilentlyContinue
    if ($command) { return (Split-Path -Parent $command.Source) }
    return ""
}

function Test-Database([string]$Psql, [string]$HostName, [int]$Port, [string]$User, [string]$Database, [string]$Password) {
    $previous = $env:PGPASSWORD
    try {
        $env:PGPASSWORD = $Password
        & $Psql -h $HostName -p $Port -U $User -d $Database -w -Atc "SELECT 1" *> $null
        return $LASTEXITCODE -eq 0
    } finally {
        $env:PGPASSWORD = $previous
    }
}

$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "Environnement virtuel introuvable. Lancez d'abord : .\scripts\setup.ps1"
}
if (-not (Test-Path -LiteralPath (Join-Path $root ".env"))) {
    throw "Fichier .env introuvable. Lancez d'abord : .\scripts\setup.ps1"
}

$envValues = Read-EnvFile (Join-Path $root ".env")
$pgData = Join-Path $root ".pgdata"
$startedDatabase = $false
$pgCtl = $null
if ((Test-Path -LiteralPath $pgData) -and $envValues.ContainsKey("DATABASE_URL")) {
    $dbUri = [uri]$envValues["DATABASE_URL"]
    $dbHost = $dbUri.Host
    $dbPort = if ($dbUri.Port -gt 0) { $dbUri.Port } else { 5432 }
    $dbName = $dbUri.AbsolutePath.TrimStart("/")
    if ($dbHost -in @("127.0.0.1", "localhost")) {
        $pgBin = Find-PgBin
        if (-not $pgBin) { throw "PostgreSQL est introuvable mais un cluster local existe." }
        $pgCtl = Join-Path $pgBin "pg_ctl.exe"
        $psql = Join-Path $pgBin "psql.exe"
        $userInfo = $dbUri.UserInfo
        $separator = $userInfo.IndexOf(":")
        if ($separator -lt 1) { throw "DATABASE_URL doit contenir un utilisateur et un mot de passe." }
        $dbUser = [uri]::UnescapeDataString($userInfo.Substring(0, $separator))
        $dbPassword = [uri]::UnescapeDataString($userInfo.Substring($separator + 1))
        $databaseReady = Test-Database $psql $dbHost $dbPort $dbUser $dbName $dbPassword
        if (-not $databaseReady) {
            Write-Host "Démarrage de PostgreSQL local..." -ForegroundColor Cyan
            & $pgCtl -D $pgData -l (Join-Path $pgData "postgres.log") -o "-p $dbPort" start
            if ($LASTEXITCODE -ne 0) {
                throw "PostgreSQL local n'a pas démarré. Consultez $pgData\postgres.log."
            }
            $startedDatabase = $true
            $ready = $false
            for ($i = 0; $i -lt 30; $i++) {
                if (Test-Database $psql $dbHost $dbPort $dbUser $dbName $dbPassword) {
                    $ready = $true
                    break
                }
                Start-Sleep -Milliseconds 500
            }
            if (-not $ready) {
                throw "PostgreSQL local n'est pas joignable."
            }
        }
    }
}

$waitress = Join-Path $root ".venv\Scripts\waitress-serve.exe"
if (-not (Test-Path -LiteralPath $waitress)) {
    throw "Waitress est introuvable. Relancez : .\scripts\setup.ps1"
}

& $venvPython manage.py migrate --noinput | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "La migration de la base a échoué."
}
& $venvPython manage.py collectstatic --noinput *> $null
if ($LASTEXITCODE -ne 0) {
    throw "La collecte des fichiers statiques a échoué."
}

Write-Host ""
Write-Host "LaundryMate — Pressing Elegance" -ForegroundColor Green
if ($Bind -eq "0.0.0.0") {
    Write-Host "Local : http://127.0.0.1:$Port"
    try {
        $address = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
            Select-Object -First 1
        if ($address) { Write-Host "Réseau : http://$($address.IPAddress):$Port" }
    } catch { }
} else {
    Write-Host "Ouvrez : http://127.0.0.1:$Port"
}
Write-Host "Ctrl+C pour arrêter le serveur." -ForegroundColor DarkGray
Write-Host ""

try {
    $listenAddress = $Bind + ":" + $Port
    & $waitress ("--listen=" + $listenAddress) "config.wsgi:application"
} finally {
    if ($startedDatabase -and $pgCtl) {
        & $pgCtl -D $pgData stop -m fast *> $null
    }
}
