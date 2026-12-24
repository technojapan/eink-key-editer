# E-Ink key editer 説明書 PDF 自動生成スクリプト
# 使い方: powershell -ExecutionPolicy Bypass -File docs\manual\build_pdf.ps1

$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$htmlPath = Join-Path $dir "manual.html"
$pdfPath = Join-Path $dir "E-Ink_key_editer_manual_v1.0.2.pdf"

$edge = @(
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $edge) {
    throw "Microsoft Edge または Google Chrome が見つかりません。"
}

$htmlUri = ([System.Uri]$htmlPath).AbsoluteUri
$tempProfile = Join-Path $env:TEMP "eink_manual_edge_profile"
New-Item -ItemType Directory -Force -Path $tempProfile | Out-Null

Start-Process -FilePath $edge -ArgumentList @(
    "--headless",
    "--disable-gpu",
    "--no-pdf-header-footer",
    "--user-data-dir=$tempProfile",
    "--print-to-pdf=$pdfPath",
    $htmlUri
) -Wait -NoNewWindow

if (-not (Test-Path $pdfPath)) {
    throw "PDF の生成に失敗しました。"
}

Write-Output "PDF 生成完了: $pdfPath"
