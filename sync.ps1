<#
.SYNOPSIS
  stone-qiandao 技能同步脚本：首次 clone，之后每次 pull 到最新。

.DESCRIPTION
  默认装到 ~/.agents/skills/stone-qiandao（Agent 的通用技能目录）。
  目标目录已存在且是 git 仓库时，执行 fast-forward 拉取；不是 git 仓库则报错不动它，
  避免把你手工改过的目录覆盖掉。

.EXAMPLE
  pwsh -File sync.ps1
  pwsh -File sync.ps1 -Target "C:\Users\me\.doubao\user_skills\stone-qiandao"
  pwsh -File sync.ps1 -Check      # 只看本地与远端是否一致，不改动
#>
param(
    [string]$Target = (Join-Path $HOME ".agents\skills\stone-qiandao"),
    [string]$Repo = "https://github.com/303528084/stone-qiandao.git",
    [string]$Branch = "master",
    [switch]$Check
)

$ErrorActionPreference = "Stop"

function Invoke-Git {
    param([string[]]$GitArgs)
    $out = & git @GitArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs -join ' ') 失败：`n$out" }
    return $out
}

if (Test-Path (Join-Path $Target ".git")) {
    Write-Host "[i] 已存在 Git 仓库：$Target"
    if ($Check) {
        Invoke-Git @("-C", $Target, "fetch", "origin", $Branch) | Out-Null
        $local  = (Invoke-Git @("-C", $Target, "rev-parse", "HEAD")).ToString().Trim()
        $remote = (Invoke-Git @("-C", $Target, "rev-parse", "origin/$Branch")).ToString().Trim()
        if ($local -eq $remote) { Write-Host "[√] 已是最新：$($local.Substring(0,7))" }
        else { Write-Host "[!] 落后远端：本地 $($local.Substring(0,7)) / 远端 $($remote.Substring(0,7))" }
        exit 0
    }

    $before = (Invoke-Git @("-C", $Target, "rev-parse", "HEAD")).ToString().Trim()
    Invoke-Git @("-C", $Target, "pull", "--ff-only", "origin", $Branch) | Out-Null
    $after = (Invoke-Git @("-C", $Target, "rev-parse", "HEAD")).ToString().Trim()
    if ($before -eq $after) { Write-Host "[√] 已是最新：$($after.Substring(0,7))" }
    else { Write-Host "[√] 已更新 $($before.Substring(0,7)) -> $($after.Substring(0,7))" }
    exit 0
}

if (Test-Path $Target) {
    throw "目标目录已存在但不是 Git 仓库：$Target`n请先挪走或换个 -Target，避免覆盖你改动过的副本。"
}

$parent = Split-Path -Parent $Target
if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
Write-Host "[i] 首次安装到：$Target"
Invoke-Git @("clone", "--depth", "1", "--branch", $Branch, $Repo, $Target) | Out-Null
$head = (Invoke-Git @("-C", $Target, "rev-parse", "HEAD")).ToString().Trim()
Write-Host "[√] 完成，当前版本：$($head.Substring(0,7))"
Write-Host "[i] SKILL.md：$(Join-Path $Target 'SKILL.md')"