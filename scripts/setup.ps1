[CmdletBinding()]
param(
    [string]$AdminUsername = "admin",
    [string]$AdminPassword = "",
    [string]$DatabaseUrl = "",
    [int]$PostgresPort = 55433
)

$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function New-RandomText([int]$Bytes = 36) {
    $buffer = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($buffer)
    $rng.Dispose()
    return [Convert]::ToBase64String($buffer).Replace("+", "A").Replace("/", "B").TrimEnd("=")
}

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
    throw "PostgreSQL n'a pas été trouvé. Installez PostgreSQL 14+ ou renseignez DATABASE_URL vers une base existante."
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

Write-Step "Préparation de l'environnement Python"
$venvDir = Join-Path $root ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    $created = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.13 -m venv $venvDir
        if ($LASTEXITCODE -eq 0) { $created = $true }
    }
    if (-not $created) {
        & python -m venv $venvDir
        if ($LASTEXITCODE -eq 0) { $created = $true }
    }
    if (-not $created) {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            & py -3.13 -m venv --without-pip $venvDir
        } else {
            & python -m venv --without-pip $venvDir
        }
        $bootstrap = Join-Path $root "get-pip.py"
        Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $bootstrap -UseBasicParsing
        & $venvPython $bootstrap --no-warn-script-location
        Remove-Item -LiteralPath $bootstrap -ErrorAction SilentlyContinue
    }
}
if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "La création de l'environnement virtuel a échoué."
}
& $venvPython -m pip install --disable-pip-version-check -r (Join-Path $root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "L'installation des dépendances Python a échoué." }

Write-Step "Configuration de l'application"
$envPath = Join-Path $root ".env"
$envValues = Read-EnvFile $envPath
$isNewEnv = -not (Test-Path -LiteralPath $envPath)

if ($DatabaseUrl) {
    if (-not $isNewEnv) {
        Write-Host "Un fichier .env existe déjà : DATABASE_URL n'est pas modifiée." -ForegroundColor Yellow
    } else {
        $envValues["DATABASE_URL"] = $DatabaseUrl
    }
}

if ($isNewEnv) {
    if (-not $envValues.ContainsKey("DATABASE_URL")) {
        $dbPassword = New-RandomText 24
        $encodedPassword = [uri]::EscapeDataString($dbPassword)
        $envValues["DATABASE_URL"] = "postgresql://laundrymate:$encodedPassword@127.0.0.1:$PostgresPort/laundrymate"
    }
    if (-not $envValues.ContainsKey("DJANGO_SECRET_KEY")) {
        $envValues["DJANGO_SECRET_KEY"] = New-RandomText 48
    }
    $lanIp = ""
    try {
        $address = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
            Select-Object -First 1
        if ($address) { $lanIp = $address.IPAddress }
    } catch { }
    $hosts = "127.0.0.1,localhost"
    $trusted = "http://127.0.0.1:8000,http://localhost:8000"
    if ($lanIp) {
        $hosts = "$hosts,$lanIp"
        $trusted = "$trusted,http://$lanIp`:8000"
    }
    $envValues["DJANGO_DEBUG"] = "False"
    $envValues["ALLOWED_HOSTS"] = $hosts
    $envValues["CSRF_TRUSTED_ORIGINS"] = $trusted
    $envValues["SITE_NAME"] = "Pressing Elegance"
    $envValues["SITE_TAGLINE"] = "Gestion de pressing"
    $envValues["APP_NAME"] = "LaundryMate"
    $envValues["SITE_BASE_URL"] = ""
    $envValues["DJANGO_TIME_ZONE"] = "Africa/Casablanca"

    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("# Généré par scripts/setup.ps1. Ne pas versionner ce fichier.")
    foreach ($key in @("DJANGO_SECRET_KEY","DJANGO_DEBUG","ALLOWED_HOSTS","CSRF_TRUSTED_ORIGINS","DATABASE_URL","SITE_NAME","SITE_TAGLINE","APP_NAME","SITE_BASE_URL","DJANGO_TIME_ZONE")) {
        if ($envValues.ContainsKey($key)) { $lines.Add("$key=$($envValues[$key])") }
    }
    [System.IO.File]::WriteAllText($envPath, ($lines -join "`n") + "`n", (New-Object System.Text.UTF8Encoding($false)))
    $envValues = Read-EnvFile $envPath
}

if (-not $envValues.ContainsKey("DJANGO_SECRET_KEY") -or -not $envValues.ContainsKey("DATABASE_URL")) {
    throw "Le fichier .env existant est incomplet. Ajoutez DJANGO_SECRET_KEY et DATABASE_URL."
}

$dbUri = [uri]$envValues["DATABASE_URL"]
$dbHost = $dbUri.Host
$dbPort = if ($dbUri.Port -gt 0) { $dbUri.Port } else { 5432 }
$dbName = $dbUri.AbsolutePath.TrimStart("/")
$userInfo = $dbUri.UserInfo
$separator = $userInfo.IndexOf(":")
if ($separator -lt 1) { throw "DATABASE_URL doit contenir un utilisateur et un mot de passe." }
$dbUser = [uri]::UnescapeDataString($userInfo.Substring(0, $separator))
$dbPassword = [uri]::UnescapeDataString($userInfo.Substring($separator + 1))

$pgData = Join-Path $root ".pgdata"
$pgDataExists = Test-Path -LiteralPath $pgData
$localDatabase = ($dbHost -in @("127.0.0.1", "localhost")) -and ($pgDataExists -or ($dbPort -eq $PostgresPort -and $dbUser -eq "laundrymate" -and $dbName -eq "laundrymate"))

if ($localDatabase) {
    $pgBin = Find-PgBin
    $pgCtl = Join-Path $pgBin "pg_ctl.exe"
    $initdb = Join-Path $pgBin "initdb.exe"
    $psql = Join-Path $pgBin "psql.exe"
    $createdb = Join-Path $pgBin "createdb.exe"

    if (-not (Test-Path -LiteralPath $pgData)) {
        Write-Step "Création de la base PostgreSQL locale"
        if ($dbUser -ne "laundrymate" -or $dbName -ne "laundrymate") {
            throw "Le cluster local attend l'utilisateur et la base « laundrymate »."
        }
        $passwordFile = Join-Path $root ".setup-db-password.tmp"
        [System.IO.File]::WriteAllText($passwordFile, $dbPassword, (New-Object System.Text.UTF8Encoding($false)))
        & $initdb -D $pgData -U $dbUser --auth-local=scram-sha-256 --auth-host=scram-sha-256 --pwfile=$passwordFile --encoding=UTF8
        Remove-Item -LiteralPath $passwordFile -ErrorAction SilentlyContinue
        if ($LASTEXITCODE -ne 0) { throw "L'initialisation de PostgreSQL a échoué." }
    }

    & $pgCtl -D $pgData status *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Step "Démarrage de PostgreSQL local"
        & $pgCtl -D $pgData -l (Join-Path $pgData "postgres.log") -o "-p $dbPort" start
        if ($LASTEXITCODE -ne 0) {
            throw "PostgreSQL local n'a pas démarré. Consultez $pgData\postgres.log."
        }
    }

    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        if (Test-Database $psql "127.0.0.1" $dbPort $dbUser "postgres" $dbPassword) { $ready = $true; break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { throw "PostgreSQL local n'est pas joignable." }

    $previous = $env:PGPASSWORD
    $env:PGPASSWORD = $dbPassword
    $exists = & $psql -h 127.0.0.1 -p $dbPort -U $dbUser -d postgres -w -Atc "SELECT 1 FROM pg_database WHERE datname='$dbName'"
    if (-not $exists) {
        & $createdb -h 127.0.0.1 -p $dbPort -U $dbUser -w $dbName
        if ($LASTEXITCODE -ne 0) { throw "La création de la base $dbName a échoué." }
    }
    $env:PGPASSWORD = $previous
}

Write-Step "Migration de la base"
& $venvPython manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw "La migration Django a échoué." }

Write-Step "Catalogue par défaut"
& $venvPython manage.py seed_catalog
if ($LASTEXITCODE -ne 0) { throw "Le catalogue par défaut n'a pas pu être créé." }

Write-Step "Fichiers statiques"
& $venvPython manage.py collectstatic --noinput *> $null
if ($LASTEXITCODE -ne 0) { throw "La collecte des fichiers statiques a échoué." }

Write-Step "Compte propriétaire"
if ($AdminPassword) {
    $env:OWNER_PASSWORD = $AdminPassword
} else {
    Remove-Item Env:OWNER_PASSWORD -ErrorAction SilentlyContinue
}
& $venvPython manage.py create_owner --username $AdminUsername
if ($LASTEXITCODE -ne 0) { throw "La création du compte propriétaire a échoué." }
Remove-Item Env:OWNER_PASSWORD -ErrorAction SilentlyContinue

Write-Step "Terminé"
Write-Host "L'application est prête." -ForegroundColor Green
Write-Host "Démarrez-la avec :  .\scripts\run.ps1"
Write-Host "Puis ouvrez :       http://127.0.0.1:8000"
if (-not $AdminPassword) {
    Write-Host "Si le compte vient d'être créé, le mot de passe a été affiché ci-dessus." -ForegroundColor Yellow
}
