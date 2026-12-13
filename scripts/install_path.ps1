<#
.SYNOPSIS
    Thêm thư mục scripts của ToolMeme vào User PATH trên Windows.
#>

$ErrorActionPreference = "Stop"

$scriptsDir = $PSScriptRoot
$currentUserPath = [Environment]::GetEnvironmentVariable("Path", "User")

if ([string]::IsNullOrWhiteSpace($currentUserPath)) {
    $pathEntries = @()
} else {
    $pathEntries = $currentUserPath -split ";" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
}

$alreadyExists = $false
foreach ($entry in $pathEntries) {
    if ($entry.TrimEnd("\").Equals($scriptsDir.TrimEnd("\"), [System.StringComparison]::OrdinalIgnoreCase)) {
        $alreadyExists = $true
        break
    }
}

if ($alreadyExists) {
    Write-Host "Thư mục đã có trong User PATH: $scriptsDir" -ForegroundColor Yellow
} else {
    $newEntries = $pathEntries + $scriptsDir
    $newUserPath = $newEntries -join ";"
    [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
    Write-Host "Đã thêm vào User PATH: $scriptsDir" -ForegroundColor Green
}

Write-Host "Hoàn tất! Hãy mở lại CMD/PowerShell hoặc Win + R và chạy: toolmeme" -ForegroundColor Cyan
