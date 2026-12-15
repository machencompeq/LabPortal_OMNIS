# 主機 DESKTOP-UM87FMH：登入後由工作排程器「Ollama 地端 LLM」執行，在背景跑 ollama serve，並守保留時段。
# 不用 Ollama 系統匣程式：它會自己下載更新，版本不固定。
# 設定只在這個行程裡生效，不改使用者環境變數。為什麼這樣設，見 ../docx/部署架構.md「資源分配」。

$env:OLLAMA_HOST = "127.0.0.1:11434"      # 只給本機用；要給 VM 連，先改 Norton 規則（見部署架構.md 步驟 2）
$env:OLLAMA_MAX_LOADED_MODELS = "1"       # 顯卡上同時只放一個模型，換模型時排隊
$env:OLLAMA_NUM_PARALLEL = "2"            # 同一模型同時 2 個請求
$env:OLLAMA_CONTEXT_LENGTH = "16384"
$env:OLLAMA_FLASH_ATTENTION = "1"
$env:OLLAMA_KV_CACHE_TYPE = "q8_0"        # 上下文記憶體減半
$env:OLLAMA_KEEP_ALIVE = "5m"             # 閒置 5 分鐘就從顯卡卸載，讓出 GPU（VoxLink 轉錄等）
$env:OLLAMA_GPU_OVERHEAD = "1073741824"   # 預留 1 GiB 給 Windows 桌面（這張卡也接螢幕）
$env:OLLAMA_NO_CLOUD = "1"               # 關掉雲端模型：提示詞不得送到 ollama.com

$exe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
$logDir = Join-Path $env:LOCALAPPDATA "Ollama"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir "serve.log"
if ((Test-Path $log) -and (Get-Item $log).Length -gt 20MB) { Move-Item -Force $log "$log.old" }

# 保留時段（../../Scheduler/保留時段.json）：別的專案保留 GPU 時，Ollama 停掉讓路，時段結束再開。
# 每分鐘檢查一次。檢查程式出錯時照常開（不能因為時段檔打錯字讓 LLM 停擺）。
$py = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
$check = Join-Path $PSScriptRoot "..\..\Scheduler\reservation.py"

function Write-Log($msg) { Add-Content -Path $log -Value ("{0} [守門] {1}" -f (Get-Date -Format s), $msg) -Encoding UTF8 }

# GPU 仲裁器（gpu_gate.py）：對外通道接它的 11436，它再轉 Ollama；大任務申請顯卡時 LLM 排隊退讓。
$gate = Join-Path $PSScriptRoot "gpu_gate.py"
$gateLog = Join-Path $logDir "gate.log"
function Start-Gate {
    $alive = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like "*gpu_gate.py*" }
    if (-not $alive) {
        Write-Log "啟動 GPU 仲裁器"
        $env:PYTHONIOENCODING = "utf-8"
        Start-Process -FilePath cmd.exe -ArgumentList "/c `"`"$py`" `"$gate`" >> `"$gateLog`" 2>&1`"" -WindowStyle Hidden
    }
}

# 地端生圖服務（../imagegen/server.py，127.0.0.1:11438）：仲裁器把 /v1/images/ 轉給它。閒置不佔顯卡。
$imgDir = Join-Path $PSScriptRoot "..\imagegen"
$imgPy  = Join-Path $imgDir ".venv\Scripts\python.exe"
$imgLog = Join-Path $logDir "imagegen.log"
function Start-ImageGen {
    if (-not (Test-Path $imgPy)) { return }
    $alive = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like "*imagegen*server.py*" }
    if (-not $alive) {
        Write-Log "啟動生圖服務"
        $env:PYTHONIOENCODING = "utf-8"
        Start-Process -FilePath cmd.exe -WorkingDirectory $imgDir -ArgumentList "/c `"`"$imgPy`" `"$imgDir\server.py`" >> `"$imgLog`" 2>&1`"" -WindowStyle Hidden
    }
}

while ($true) {
    & $py $check --as LOCALLLM --need gpu 2>$null
    $reserved = ($LASTEXITCODE -eq 75)
    $running = Get-Process -Name ollama -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }
    if ($reserved -and $running) {
        Write-Log "保留時段開始，停止 Ollama 讓出 GPU"
        $running | Stop-Process -Force -Confirm:$false
    } elseif (-not $reserved -and -not $running) {
        Write-Log "啟動 ollama serve"
        # 用 cmd 轉向：PowerShell 5.1 的 >> 會寫成 UTF-16，還會把 stderr 每行包成錯誤物件
        Start-Process -FilePath cmd.exe -ArgumentList "/c `"`"$exe`" serve >> `"$log`" 2>&1`"" -WindowStyle Hidden
    }
    Start-Gate
    Start-ImageGen
    Start-Sleep -Seconds 60
}
