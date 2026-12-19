# 主機 DESKTOP-UM87FMH：登入後由工作排程器「VoxLink 轉錄」執行，向 VM 領轉錄工作。
# 金鑰 VOXLINK_WORKER_TOKEN 放在使用者環境變數（從 VM ~/voxlink/.env 取來，不進 git、不印出）。
# GPU 規則照 專案/ComputeQueue/docx/GPU使用規則.md：LLM 優先、保留時段讓路（worker 自己會檢查）。

$root = Split-Path $PSScriptRoot -Parent
$py = Join-Path $root ".venv\Scripts\python.exe"
$env:VOXLINK_API = [Environment]::GetEnvironmentVariable("VOXLINK_API", "User")
$env:VOXLINK_WORKER_TOKEN = [Environment]::GetEnvironmentVariable("VOXLINK_WORKER_TOKEN", "User")
$env:PYTHONUTF8 = "1"
# 執行時離線：模型只從本機快取載入（GPU使用規則.md 第 4 節）
$env:HF_HUB_OFFLINE = "1"
$logDir = Join-Path $env:LOCALAPPDATA "VoxLink"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir "worker.log"
Set-Location $root

while ($true) {
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 20MB) { Move-Item -Force $log "$log.old" }
    # 用 cmd 轉向：PowerShell 5.1 的 >> 會寫成 UTF-16
    cmd.exe /c "`"$py`" -m voxlink.worker >> `"$log`" 2>&1"
    Add-Content -Path $log -Value ("{0} worker 結束（代碼 {1}），30 秒後重開" -f (Get-Date -Format s), $LASTEXITCODE) -Encoding UTF8
    Start-Sleep -Seconds 30
}
