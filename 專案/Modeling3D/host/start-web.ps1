# 3D 建模網頁：在這台開網頁服務（web.py，只聽 127.0.0.1:11439），再經反向 SSH 把它接到 VM 的 unix socket，
# VM 上 m3d-bridge 容器轉給 NPM（https://omnis.140-115-82-165.sslip.io/m3d/，只限校內，還要鑰匙）。照片和模型只留在這台。
# 由工作排程器「3D 建模網頁」在登入時啟動；服務或通道斷了，15 秒內自己重開。紀錄：%LOCALAPPDATA%\OMNIS\Modeling3D\logs\web.log
# 鑰匙：repo 外面的 Datacenter\_private\3D建模-登入金鑰.txt，旁邊那張圖用手機掃就登入。換鑰匙：刪掉那個檔，重開這個工作。
$ErrorActionPreference = 'Continue'
$app     = Split-Path $PSScriptRoot
$data    = Join-Path $env:LOCALAPPDATA 'OMNIS\Modeling3D'
$python  = Join-Path $data 'venv\Scripts\python.exe'
$private = Join-Path (Split-Path (Split-Path (Split-Path $app))) '_private'
$site    = 'https://omnis.140-115-82-165.sslip.io/m3d/'
$key     = Join-Path $env:USERPROFILE '.ssh\hcsi_vm'
$vm      = 'hcsi@140.115.82.165'
$sock    = '/home/hcsi/m3d-bridge/sock/web.sock'
$logs    = Join-Path $data 'logs'
$log     = Join-Path $logs 'web.log'
New-Item -ItemType Directory -Force $logs | Out-Null
function Write-WebLog($msg) { Add-Content -Path $log -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" -Encoding UTF8 }

# 上次斷線留下的 socket 檔要先刪（sshd 的 StreamLocalBindUnlink 是 no），否則通道綁不上。
# 一定要限時：2026-12-25 19:53 斷線後，這一行等一台沒有回應的主機等了 4 個多小時，網站就停在那裡沒有人重開。
function Clear-Socket($exe, $given, $seconds) {
  $p = Start-Process -FilePath $exe -ArgumentList $given -PassThru -NoNewWindow
  $null = $p.Handle
  if (-not $p.WaitForExit($seconds * 1000)) { $p.Kill(); Write-WebLog "刪舊的 socket 等了 $seconds 秒沒有回應，下一輪再試"; return $false }
  return $true
}

$web = $null; $tunnel = $null
while ($true) {
  if ($null -eq $web -or $web.HasExited) {
    if ($web) { Write-WebLog "網頁服務停了（exit $($web.ExitCode)），重開" } else { Write-WebLog '開網頁服務' }
    $web = Start-Process -FilePath $python -PassThru -NoNewWindow -WorkingDirectory $data -RedirectStandardOutput (Join-Path $logs 'web-out.log') -RedirectStandardError (Join-Path $logs 'web-err.log') `
      -ArgumentList '-X', 'utf8', "`"$(Join-Path $app 'web.py')`"", 'serve', '--key-file', "`"$(Join-Path $private '3D建模-登入金鑰.txt')`"", '--site', $site
    $null = $web.Handle          # 不先拿一次，結束後讀不到結束碼
  }
  if ($null -eq $tunnel -or $tunnel.HasExited) {
    if ($tunnel) { Write-WebLog "通道斷線（exit $($tunnel.ExitCode)），重連" } else { Write-WebLog '接通道' }
    $null = Clear-Socket 'ssh' @('-i', "`"$key`"", '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', $vm, "`"rm -f $sock`"") 40
    $tunnel = Start-Process -FilePath 'ssh' -PassThru -NoNewWindow -RedirectStandardError (Join-Path $logs 'web-tunnel.log') `
      -ArgumentList '-i', "`"$key`"", '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=3', '-N', '-R', "${sock}:127.0.0.1:11439", $vm
    $null = $tunnel.Handle
  }
  Start-Sleep -Seconds 15
}
