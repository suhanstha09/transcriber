#!/usr/bin/env pwsh
# Windows Call Transcriber Installation Script
# Sets up C:\CallTranscriber\venv, installs requirements, adds
# StartTranscriber.vbs to Windows Startup, and launches the worker.

Write-Host "=== Nepal Police Call Transcriber - Windows Installer ===" -ForegroundColor Cyan

# ── 1. Determine installation directory ──────────────────────────────
$INSTALL_DIR = "C:\CallTranscriber"
if (-not (Test-Path $INSTALL_DIR)) {
    New-Item -ItemType Directory -Path $INSTALL_DIR | Out-Null
    Write-Host "Created $INSTALL_DIR" -ForegroundColor Yellow
}

# ── 2. Create isolated venv ────────────────────────────────────────
$venv_python = Join-Path $INSTALL_DIR "venv\Scripts\python.exe"
$venv_pip = Join-Path $INSTALL_DIR "venv\Scripts\pip.exe"

if (-not (Test-Path $venv_python)) {
    Write-Host "Creating Python venv..." -ForegroundColor Cyan
    python3 -m venv $INSTALL_DIR\venv
} else {
    Write-Host "Venv already exists at $INSTALL_DIR\venv" -ForegroundColor Yellow
}

# ── 3. Copy source files into the venv structure ────────────────────
Write-Host "Copying transcriber files..." -ForegroundColor Cyan
Copy-Item -Path "$PWD\*" -Destination $INSTALL_DIR -Recurse -Force

# Ensure critical files exist
$required_files = @(
    "worker_windows.py",
    "conversation_detector.py",
    "incident_classifier.py",
    "nepali_normalizer.py",
    "requirements-windows.txt",
    "setup_models.py"
)
foreach ($f in $required_files) {
    if (-not (Test-Path Join-Path $INSTALL_DIR $f)) {
        Write-Host "WARNING: $f not found in source" -ForegroundColor Red
    }
}

# ── 4. Install requirements-windows.txt (prefer wheels if present) ─
Write-Host "Installing requirements..." -ForegroundColor Cyan
$wheels_dir = Join-Path $PWD "deploy\wheels"
if (Test-Path $wheels_dir) {
    Write-Host "Using offline wheels from $wheels_dir" -ForegroundColor Cyan
    & $venv_pip install --find-links $wheels_dir --no-index -r "$PWD\requirements-windows.txt"
} else {
    Write-Host "Downloading packages online..." -ForegroundColor Yellow
    & $venv_pip install -r "$PWD\requirements-windows.txt"
}

# ── 5. Copy StartTranscriber.vbs to Windows Startup ────────────────
$startup_dir = [Environment]::GetFolderPath("Startup")
$vbs_dest = Join-Path $startup_dir "StartTranscriber.vbs"

Copy-Item -Path "$PWD\deploy\StartTranscriber.vbs" -Destination $vbs_dest -Force
Write-Host "Added StartTranscriber.vbs to Windows Startup" -ForegroundColor Green

# ── 6. Launch the worker silently ──────────────────────────────────
Write-Host "Launching transcriber worker..." -ForegroundColor Cyan
Start-Process -FilePath $venv_python `
    -ArgumentList "`"$INSTALL_DIR\worker_windows.py`"" `
    -WindowStyle Hidden

Write-Host "=== Installation complete ===" -ForegroundColor Cyan
Write-Host "The transcriber will auto-launch at every Windows login." -ForegroundColor Cyan
Write-Host "Check C:\CallTranscriber\transcripts\ for saved .txt call records." -ForegroundColor Cyan