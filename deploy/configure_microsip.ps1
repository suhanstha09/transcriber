param(
    [string]$ConfigPath = (Join-Path $env:APPDATA "MicroSIP\microsip.ini")
)

$ErrorActionPreference = "Stop"

if (Get-Process -Name "MicroSIP" -ErrorAction SilentlyContinue) {
    throw "Close MicroSIP before applying its call-event settings."
}

if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) {
    throw "MicroSIP settings were not found at '$ConfigPath'. For a portable installation, pass -ConfigPath with the path to microsip.ini."
}

$helperFiles = @(
    "microsip_incoming.vbs",
    "microsip_call_start.vbs",
    "microsip_call_end.vbs"
)
foreach ($file in $helperFiles) {
    $path = Join-Path $PSScriptRoot $file
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Required MicroSIP event helper is missing: $path"
    }
}

$backupPath = "$ConfigPath.before-transcriber-$(Get-Date -Format 'yyyyMMdd-HHmmss').bak"
Copy-Item -LiteralPath $ConfigPath -Destination $backupPath

if (-not ("MicroSipIniWriter" -as [type])) {
    Add-Type -TypeDefinition @"
using System.Runtime.InteropServices;

public static class MicroSipIniWriter {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern bool WritePrivateProfileString(
        string section, string key, string value, string filePath);
}
"@
}

$settings = @{
    cmdIncomingCall = (Join-Path $PSScriptRoot "microsip_incoming.vbs")
    cmdCallStart = (Join-Path $PSScriptRoot "microsip_call_start.vbs")
    cmdCallEnd = (Join-Path $PSScriptRoot "microsip_call_end.vbs")
}

foreach ($key in $settings.Keys) {
    $success = [MicroSipIniWriter]::WritePrivateProfileString(
        "Settings", $key, $settings[$key], $ConfigPath)
    if (-not $success) {
        throw "Could not set '$key' in '$ConfigPath'. Windows error: $([Runtime.InteropServices.Marshal]::GetLastWin32Error())"
    }
}

Write-Host "MicroSIP call events are configured. Restart MicroSIP to apply them." -ForegroundColor Green
Write-Host "Backup saved to: $backupPath"
