# 地端 LLM 對外通道：把主機的 GPU 仲裁器（127.0.0.1:11436，後面才是 Ollama 11434）經反向 SSH 接到 VM 的 unix socket，
# VM 上 llm-bridge 容器再轉給 NPM（https://omnis.140-115-82-165.sslip.io/v1/，要 API key、只限校內）。
# 由工作排程器「地端 LLM 通道」在登入時啟動；斷線 15 秒後重連。log：%LOCALAPPDATA%\Ollama\tunnel.log
$ErrorActionPreference = 'Continue'
$key  = Join-Path $env:USERPROFILE '.ssh\hcsi_vm'
$vm   = 'hcsi@140.115.82.165'
$sock = '/home/hcsi/llm-bridge/sock/ollama.sock'
$log  = Join-Path $env:LOCALAPPDATA 'Ollama\tunnel.log'
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
function Write-TunnelLog($msg) { Add-Content -Path $log -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" -Encoding UTF8 }

while ($true) {
  # sshd 的 StreamLocalBindUnlink 是 no：上次斷線留下的 socket 檔要先刪，否則綁不上
  & ssh -i $key -o BatchMode=yes -o ConnectTimeout=20 $vm "rm -f $sock" 2>$null
  Write-TunnelLog '連線'
  & ssh -i $key -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 `
        -N -R "${sock}:127.0.0.1:11436" $vm 2>> $log
  Write-TunnelLog "斷線（exit $LASTEXITCODE），15 秒後重連"
  Start-Sleep -Seconds 15
}
