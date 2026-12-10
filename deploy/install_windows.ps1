#!/usr/bin/env pwsh
$ErrorActionPreference = "Stop"

$installDir = "C:\CallTranscriber"
$sourceRoot = Split-Path -Parent $PSScriptRoot
$venvDir = Join-Path $installDir "venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
$venvPip = Join-Path $venvDir "Scripts\pip.exe"

$runtimeFiles = @(
    "conversation_detector.py",
    "incident_classifier.py",
    "nepali_normalizer.py",
    "worker_windows.py",
    "requirements-windows.txt",
    "web\index.html",
    "deploy\README_WINDOWS.txt",
    "deploy\softphone_hook.py",
    "deploy\configure_microsip.ps1",
    "deploy\microsip_incoming.vbs",
    "deploy\microsip_call_start.vbs",
    "deploy\microsip_call_end.vbs",
    "deploy\StartTranscriber.vbs",
    "chrome_extension\manifest.json",
    "chrome_extension\background.js",
    "chrome_extension\dashboard.html",
    "chrome_extension\dashboard.js",
    "chrome_extension\transcript_summary.js",
    "models\ne\model.int8.onnx",
    "models\hi\model.int8.onnx",
    "models\tokens.txt"
)

try {
    if ($env:OS -ne "Windows_NT" -or -not [Environment]::Is64BitOperatingSystem) {
        throw "This installer requires 64-bit Windows 10 or 11."
    }

    foreach ($relativePath in $runtimeFiles) {
        $sourcePath = Join-Path $sourceRoot $relativePath
        if (-not (Test-Path -LiteralPath $sourcePath -PathType Leaf)) {
            throw "Required deployment file is missing: $sourcePath"
        }
    }

    $pythonExe = $null
    $pythonArgs = @()
    $pyLauncher = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        & $pyLauncher.Source -3 --version
        if ($LASTEXITCODE -eq 0) {
            $pythonExe = $pyLauncher.Source
            $pythonArgs = @("-3")
        }
    }

    if (-not $pythonExe) {
        $pythonCommand = Get-Command "python.exe" -ErrorAction SilentlyContinue
        if (-not $pythonCommand) {
            throw "Python 3 was not found. Install Python 3 and rerun this installer."
        }
        & $pythonCommand.Source --version
        if ($LASTEXITCODE -ne 0) {
            throw "The Python executable could not be started: $($pythonCommand.Source)"
        }
        $pythonExe = $pythonCommand.Source
    }

    & $pythonExe @pythonArgs -c "import sys; raise SystemExit(sys.version_info.major != 3)"
    if ($LASTEXITCODE -ne 0) {
        throw "Python 3 is required. Install Python 3 and rerun this installer."
    }

    New-Item -ItemType Directory -Path $installDir -Force | Out-Null

    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        Write-Host "Creating isolated Python environment..." -ForegroundColor Cyan
        & $pythonExe @pythonArgs -m venv $venvDir
        if ($LASTEXITCODE -ne 0) {
            throw "Could not create the virtual environment."
        }
    }

    Write-Host "Installing Python dependencies..." -ForegroundColor Cyan
    $wheelsDir = Join-Path $sourceRoot "deploy\wheels"
    $requirements = Join-Path $sourceRoot "requirements-windows.txt"
    if (Test-Path -LiteralPath $wheelsDir -PathType Container) {
        & $venvPip install --disable-pip-version-check --no-index --find-links $wheelsDir -r $requirements
    } else {
        & $venvPip install --disable-pip-version-check -r $requirements
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Dependency installation failed. Check network access or provide Windows wheels in deploy\wheels."
    }

    Write-Host "Installing application files..." -ForegroundColor Cyan
    foreach ($relativePath in $runtimeFiles) {
        $sourcePath = Join-Path $sourceRoot $relativePath
        $destinationPath = Join-Path $installDir $relativePath
        $destinationDir = Split-Path -Parent $destinationPath
        New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
        Copy-Item -LiteralPath $sourcePath -Destination $destinationPath -Force
    }

    $startupDir = [Environment]::GetFolderPath("Startup")
    if (-not $startupDir) {
        throw "Could not locate the current user's Windows Startup folder."
    }
    $startupScript = Join-Path $startupDir "StartTranscriber.vbs"
    Copy-Item -LiteralPath (Join-Path $installDir "deploy\StartTranscriber.vbs") -Destination $startupScript -Force

    $workerPath = Join-Path $installDir "worker_windows.py"
    $runningWorker = Get-CimInstance -ClassName Win32_Process |
        Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($workerPath, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
        Select-Object -First 1
    if ($runningWorker) {
        Write-Host "An existing worker is running; it will use the updated files after its next restart." -ForegroundColor Yellow
    } else {
        $wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
        Start-Process -FilePath $wscript -ArgumentList @("//B", "`"$startupScript`"") -WindowStyle Hidden
    }

    Write-Host "Installation complete in $installDir." -ForegroundColor Green
    Write-Host "The worker starts at login; the operator can open $installDir\web\index.html." -ForegroundColor Cyan
    Write-Host "Transcripts are saved to the current user's Desktop\CallTranscripts folder." -ForegroundColor Cyan
} catch {
    Write-Error "Installation failed: $($_.Exception.Message)"
    exit 1
}
