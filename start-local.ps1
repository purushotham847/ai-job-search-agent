# Starts the local-first AI Job Application Agent (FastAPI + Next.js)
# Automatically picks free ports if 8000 or 3000 are already taken, or pass custom ports:
#   .\start-local.ps1 -BackendPort 8001 -FrontendPort 3001
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 3000
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$VenvDir = Join-Path $BackendDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

function Get-ListeningPorts {
    $ports = [System.Collections.Generic.HashSet[int]]::new()
    try {
        foreach ($line in (netstat -ano -p tcp)) {
            if ($line -match "LISTENING" -and $line -match ":(\d+)\s+") {
                [void]$ports.Add([int]$matches[1])
            }
        }
    } catch { }
    try {
        foreach ($line in (netstat -ano -p tcpv6)) {
            if ($line -match "LISTENING" -and $line -match ":(\d+)\s+") {
                [void]$ports.Add([int]$matches[1])
            }
        }
    } catch { }
    return $ports
}

function Test-PortFree([int]$Port, $BusyPorts) {
    if ($BusyPorts.Contains($Port)) { return $false }
    foreach ($addr in @([System.Net.IPAddress]::Loopback, [System.Net.IPAddress]::IPv6Loopback)) {
        $listener = $null
        try {
            $listener = [System.Net.Sockets.TcpListener]::new($addr, $Port)
            $listener.Server.ExclusiveAddressUse = $true
            $listener.Start()
        } catch {
            return $false
        } finally {
            if ($listener) { $listener.Stop() }
        }
    }
    return $true
}

function Find-FreePort([int]$StartPort, $BusyPorts) {
    for ($p = $StartPort; $p -lt ($StartPort + 50); $p++) {
        if (Test-PortFree $p $BusyPorts) { return $p }
    }
    throw "No free port found starting from $StartPort"
}

$BusyPorts = Get-ListeningPorts
$ChosenBackendPort = Find-FreePort $BackendPort $BusyPorts
$ChosenFrontendPort = Find-FreePort $FrontendPort $BusyPorts

if ($ChosenBackendPort -ne $BackendPort) {
    Write-Host "Port $BackendPort is busy — using backend port $ChosenBackendPort instead." -ForegroundColor Yellow
}
if ($ChosenFrontendPort -ne $FrontendPort) {
    Write-Host "Port $FrontendPort is busy — using frontend port $ChosenFrontendPort instead." -ForegroundColor Yellow
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/4] Creating Python virtual environment..." -ForegroundColor Cyan
    python -m venv $VenvDir
}

# Verify pip exists in case a previous venv creation was interrupted.
# Temporarily relax ErrorActionPreference so Windows PowerShell 5.1 does not throw on native stderr.
$ErrorActionPreference = "Continue"
& $VenvPython -m pip --version *> $null
$pipExit = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($pipExit -ne 0) {
    Write-Host "[1/4] Completing venv pip setup (ensurepip)..." -ForegroundColor Cyan
    & $VenvPython -m ensurepip --upgrade
}

# Verify core backend packages are installed (handles interrupted installs cleanly)
$ErrorActionPreference = "Continue"
& $VenvPython -c "import fastapi, uvicorn, reportlab, openpyxl" *> $null
$pkgExit = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($pkgExit -ne 0) {
    Write-Host "[2/4] Installing backend dependencies..." -ForegroundColor Cyan
    & $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt")
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "[3/4] Installing frontend dependencies (npm install)..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    npm install --no-audit --no-fund
    Pop-Location
}

$ApiUrl = "http://127.0.0.1:$ChosenBackendPort"
$CorsOrigins = "http://localhost:$ChosenFrontendPort,http://127.0.0.1:$ChosenFrontendPort"

Write-Host "[4/4] Starting FastAPI ($ApiUrl) and Next.js (http://localhost:$ChosenFrontendPort)..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$env:CORS_ORIGINS='$CorsOrigins'; Set-Location '$BackendDir'; & '$VenvPython' -m uvicorn app.main:app --host 127.0.0.1 --port $ChosenBackendPort --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$env:NEXT_PUBLIC_API_URL='$ApiUrl'; Set-Location '$FrontendDir'; npm run dev -- -p $ChosenFrontendPort"

Write-Host "Ready! Open http://localhost:$ChosenFrontendPort in your browser." -ForegroundColor Cyan
