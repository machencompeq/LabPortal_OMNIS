# 安裝 OMNIS 的 OpenCode 設定（Windows PowerShell 5.1 以上，不需要系統管理員）
#
#   .\install.ps1              安裝設定、守門外掛、Agent、指令與 Skills
#   .\install.ps1 -SetKey      順便輸入金鑰，存成你自己帳號的環境變數
#   .\install.ps1 -Uninstall   移除這個腳本放進去的東西，並還原原本的設定
#
# 已經有別的 OpenCode 設定時會停下來，不會覆蓋；確定要換再加 -Force（舊的會先備份）。
param(
  [string]$BaseUrl = "https://omnis.140-115-82-165.sslip.io",
  [string]$ConfigDir = (Join-Path $env:USERPROFILE ".config\opencode"),
  [switch]$SetKey,
  [switch]$Force,
  [switch]$Uninstall
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$utf8 = New-Object System.Text.UTF8Encoding($false)
$listFile = Join-Path $ConfigDir ".omnis-installed.json"

function Read-Utf8([string]$Path) { [IO.File]::ReadAllText($Path, $utf8) }

if ($Uninstall) {
  if (-not (Test-Path -LiteralPath $listFile)) { Write-Host "這裡沒有安裝過 OMNIS 設定：$ConfigDir"; return }
  $info = Read-Utf8 $listFile | ConvertFrom-Json
  foreach ($rel in $info.files) {
    $p = Join-Path $ConfigDir $rel
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }
    # 往上清掉變成空的資料夾；裡面還有你自己的東西就停
    $dir = Split-Path $p
    while ($dir.Length -gt $ConfigDir.Length -and (Test-Path -LiteralPath $dir) -and -not (Get-ChildItem -LiteralPath $dir -Force)) {
      Remove-Item -LiteralPath $dir
      $dir = Split-Path $dir
    }
  }
  foreach ($b in $info.backups) { Move-Item -LiteralPath (Join-Path $ConfigDir $b.backup) -Destination (Join-Path $ConfigDir $b.original) -Force }
  Remove-Item -LiteralPath $listFile
  Write-Host "已移除。環境變數 OMNIS_LLM_API_KEY 沒有動，要刪請自己刪。"
  return
}

# 1. OpenCode 2.x 有沒有裝
$oc = Get-Command opencode -ErrorAction SilentlyContinue
if (-not $oc) {
  Write-Host "還沒裝 OpenCode。請先執行：npm install -g @opencode/cli   （要 2.x；opencode-ai 是舊的 1.x）"
} else {
  $ver = "$(& $oc.Source --version | Select-Object -First 1)"
  if ($ver -match "(^|\s|v)1\.\d+\.\d+") { throw "裝到的是 OpenCode 1.x（$ver），讀不懂這份設定。請改裝：npm install -g @opencode/cli" }
  Write-Host "OpenCode：$ver"
}

# 2. 已經有別人的設定就停下來
$old = $null
$backups = @()
if (Test-Path -LiteralPath $listFile) {
  $old = Read-Utf8 $listFile | ConvertFrom-Json
  $backups = @($old.backups)
} else {
  $exist = @("opencode.jsonc", "opencode.json", "AGENTS.md" | Where-Object { Test-Path -LiteralPath (Join-Path $ConfigDir $_) })
  if ($exist.Count -and -not $Force) {
    throw "$ConfigDir 已經有 $($exist -join '、')，沒有動任何東西。要換成 OMNIS 的設定請加 -Force，原本的會備份，用 -Uninstall 可以還原。"
  }
  $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
  foreach ($f in $exist) {
    $b = "$f.before-omnis-$stamp"
    Move-Item -LiteralPath (Join-Path $ConfigDir $f) -Destination (Join-Path $ConfigDir $b)
    $backups += [pscustomobject]@{ original = $f; backup = $b }
  }
}

# 3. 複製
$script:files = @()
function Copy-Omnis([string]$From, [string]$Rel) {
  $to = Join-Path $ConfigDir $Rel
  New-Item -ItemType Directory -Force -Path (Split-Path $to) | Out-Null
  Copy-Item -LiteralPath $From -Destination $to -Force
  $script:files += $Rel
}
function Copy-OmnisDir([string]$From, [string]$Rel) {
  $root = (Resolve-Path -LiteralPath $From).Path
  foreach ($f in Get-ChildItem -LiteralPath $root -Recurse -File) { Copy-Omnis $f.FullName ($Rel + $f.FullName.Substring($root.Length)) }
}
New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
$text = (Read-Utf8 (Join-Path $here "opencode.jsonc")).Replace("__OMNIS_BASE_URL__", $BaseUrl.TrimEnd("/"))
# 採用過的開源 Skill（工具/開源skill.py 管理）
$open = Join-Path $here "..\skills-open"
$adopted = @((Read-Utf8 (Join-Path $open "清單.json") | ConvertFrom-Json)."清單" | Where-Object { $_."狀態" -eq "已採用" })
$rules = foreach ($s in $adopted) {
  $effect = if ($s."風險" -eq "低") { "allow" } else { "ask" }
  "`n    ,{ `"action`": `"skill`", `"resource`": `"$($s.id)`", `"effect`": `"$effect`" }"
}
$text = [regex]::Replace($text, "(?m)^\s*// __OMNIS_OPEN_SKILLS__.*$", [string]($rules -join ""))
[IO.File]::WriteAllText((Join-Path $ConfigDir "opencode.jsonc"), $text, $utf8)
$script:files += "opencode.jsonc"
Copy-Omnis (Join-Path $here "AGENTS.md") "AGENTS.md"
foreach ($dir in "agents", "commands", "plugins") { Copy-OmnisDir (Join-Path $here $dir) $dir }
Copy-Omnis (Join-Path $here "..\models.json") "plugins\omnis-guard\models.json"
Copy-OmnisDir (Join-Path $here "..\skills") "skills"
foreach ($s in $adopted) { Copy-OmnisDir (Join-Path $open $s.id) "skills\$($s.id)" }
# 上一版有、這一版沒有的檔案要清掉
if ($old) {
  foreach ($rel in $old.files) {
    if ($script:files -notcontains $rel) { Remove-Item -LiteralPath (Join-Path $ConfigDir $rel) -Force -ErrorAction SilentlyContinue }
  }
}
[IO.File]::WriteAllText($listFile, (@{ files = $script:files; backups = @($backups) } | ConvertTo-Json -Depth 4), $utf8)
Write-Host "已放好 $($script:files.Count) 個檔案：$ConfigDir"

# 4. 金鑰
if ($SetKey) {
  $sec = Read-Host "貼上你的 OMNIS 金鑰（畫面不會顯示）" -AsSecureString
  $key = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
  [Environment]::SetEnvironmentVariable("OMNIS_LLM_API_KEY", $key.Trim(), "User")
  Write-Host "金鑰已存成環境變數，要重新開終端機才會生效。"
} elseif (-not [Environment]::GetEnvironmentVariable("OMNIS_LLM_API_KEY", "User")) {
  Write-Host "還沒設金鑰。執行 .\install.ps1 -SetKey 輸入。"
}

# 5. 背景服務的 port 被別的 OpenCode 佔走時，先講怎麼處理
if (Get-NetTCPConnection -LocalPort 28894 -State Listen -ErrorAction SilentlyContinue) {
  Write-Host "這台電腦已經有一個 OpenCode 在背景執行。看到 port 28894 被佔用的錯誤時，執行：opencode service set port 28931"
}
Write-Host "完成。到專案資料夾執行 opencode 就能用；要網頁版執行 opencode pair。"
