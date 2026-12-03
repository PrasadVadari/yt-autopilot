# ============================================================
#  YT Autopilot - one-time Windows setup
#  Run in PowerShell from inside the project folder:
#     Set-ExecutionPolicy -Scope Process Bypass -Force; .\setup_windows.ps1
# ============================================================
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot
Write-Host "`n=== YT Autopilot setup ===`n" -ForegroundColor Yellow

function Have($cmd) { return [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
$reopen = $false

# 1) Python 3.12
$pyOk = $false
if (Have "py") { try { py -3.12 -c "print(1)" *> $null; $pyOk = $true } catch {} }
if (-not $pyOk) {
    Write-Host "Installing Python 3.12 ..." -ForegroundColor Cyan
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    $reopen = $true
}

# 2) FFmpeg
if (-not (Have "ffmpeg")) {
    Write-Host "Installing FFmpeg ..." -ForegroundColor Cyan
    winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
    $reopen = $true
}

# 3) Claude Code (uses your Claude Pro login, no API key)
if (-not (Have "claude")) {
    Write-Host "Installing Claude Code ..." -ForegroundColor Cyan
    try { winget install -e --id Anthropic.ClaudeCode --accept-package-agreements --accept-source-agreements }
    catch { Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression }
    $reopen = $true
}

if ($reopen) {
    Write-Host "`nNew programs were installed. CLOSE this PowerShell window, open a new one in this folder, and run .\setup_windows.ps1 again.`n" -ForegroundColor Yellow
    exit 0
}

# 4) Python virtual environment + packages
if (-not (Test-Path ".venv")) { py -3.12 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 5) Kokoro voice model (free, Apache-2.0) ~350 MB
New-Item -ItemType Directory -Force -Path models | Out-Null
$base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
foreach ($f in @("kokoro-v1.0.onnx", "voices-v1.0.bin")) {
    if (-not (Test-Path "models\$f")) {
        Write-Host "Downloading $f ..." -ForegroundColor Cyan
        Invoke-WebRequest "$base/$f" -OutFile "models\$f"
    }
}

# 6) Settings file for API keys
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }

# 7) Allow wake timers so the scheduled task can wake the laptop (plugged in)
try { powercfg /setacvalueindex scheme_current sub_sleep bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d 1; powercfg /setactive scheme_current } catch {}

Write-Host "`nSetup finished. Running the system check ...`n" -ForegroundColor Green
.\.venv\Scripts\python.exe run.py check
Write-Host "`nNext: log in to Claude Code once by typing:  claude   (then /exit)" -ForegroundColor Yellow
