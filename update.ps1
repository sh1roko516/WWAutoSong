<#
================================================================================
  WWAutoSong 更新脚本
================================================================================
  从 GitHub 拉取最新代码并覆盖本地（保留用户数据：config.json / songs / uploads）。
  支持两种情况：
    1) 有 .git 目录（git clone 来的）：git pull 更新；
    2) 无 .git 目录（直接 download zip 解压的）：用 GitHub 代理下载最新代码覆盖。

  用法：
    .\update.ps1                       # 用默认代理 v4.gh-proxy.org
    .\update.ps1 -Proxy "https://gh-proxy.com/"
    .\update.ps1 -NoProxy              # 不走代理，直连 GitHub
    .\update.ps1 -SkipSync             # 更新代码后不执行 uv sync

  说明：下载/克隆都用 GitHub 加速代理（如
    https://v4.gh-proxy.org/https://github.com/sh1roko516/WWAutoSong.git ）
================================================================================
#>
param(
    [string]$Proxy = "https://v4.gh-proxy.org/",   # 代理前缀（空串=直连）
    [switch]$NoProxy,                              # 直连 GitHub（不走代理）
    [switch]$SkipSync                              # 跳过 uv sync
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

$Repo = "https://github.com/sh1roko516/WWAutoSong.git"
$ZipUrl = "https://github.com/sh1roko516/WWAutoSong/archive/refs/heads/main.zip"

if ($NoProxy) { $Proxy = "" }
if ($Proxy -and -not $Proxy.EndsWith("/")) { $Proxy += "/" }

function Write-Step([string]$msg) {
    Write-Host ""
    Write-Host "==> $msg" -ForegroundColor Cyan
}
function Write-Info([string]$msg) {
    Write-Host "    $msg" -ForegroundColor Gray
}
function Write-Ok([string]$msg) {
    Write-Host "    [OK] $msg" -ForegroundColor Green
}
function Write-Warn([string]$msg) {
    Write-Host "    [!!] $msg" -ForegroundColor Yellow
}

Write-Host "======================================================================" -ForegroundColor Magenta
Write-Host "  WWAutoSong 更新" -ForegroundColor Magenta
Write-Host "======================================================================" -ForegroundColor Magenta

# ---------------------------------------------------------------------------
# 1. 确认在项目根目录
# ---------------------------------------------------------------------------
Write-Step "检查项目目录"
if (-not (Test-Path "app.py") -or -not (Test-Path "pyproject.toml")) {
    throw "未在 WWAutoSong 项目根目录运行（找不到 app.py / pyproject.toml）。"
}
Write-Ok "项目目录: $Root"

# ---------------------------------------------------------------------------
# 2. 检测 git
# ---------------------------------------------------------------------------
$git = Get-Command git -ErrorAction SilentlyContinue
$hasGit = [bool]$git
$hasGitDir = Test-Path ".git"

# ---------------------------------------------------------------------------
# 3. 获取最新代码
# ---------------------------------------------------------------------------
$tmpDir = Join-Path $env:TEMP ("wwautosong_update_" + [DateTime]::Now.ToString("yyyyMMdd_HHmmss"))
$cleanup = $false

if ($hasGitDir -and $hasGit) {
    # 情况 1：本地是 git 仓库 -> git pull
    Write-Step "检测到 git 仓库，执行 git pull"
    git pull origin main
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "直接 pull 失败，改用代理 URL 拉取..."
        git pull "$($Proxy)$Repo" main
        if ($LASTEXITCODE -ne 0) {
            throw "git pull 失败，请检查网络或代理。"
        }
    }
    Write-Ok "git pull 完成"
} else {
    # 情况 2：无 git 仓库（download zip 解压） -> 下载最新代码到临时目录
    if ($hasGit) {
        Write-Step "未检测到 .git（download zip 解压），用 git clone 拉取最新代码"
        $cloneUrl = if ($Proxy) { "$Proxy$Repo" } else { $Repo }
        Write-Info "克隆: $cloneUrl"
        git clone --depth 1 "$cloneUrl" $tmpDir
        if ($LASTEXITCODE -ne 0) {
            throw "git clone 失败，请检查网络或代理。"
        }
        $cleanup = $true
        $srcDir = $tmpDir
    } else {
        Write-Step "未检测到 git，改用 zip 下载 + 解压"
        $zipUrl = if ($Proxy) { "$Proxy$ZipUrl" } else { $ZipUrl }
        $zipPath = Join-Path $env:TEMP ("wwautosong_update_" + [DateTime]::Now.ToString("yyyyMMdd_HHmmss") + ".zip")
        Write-Info "下载: $zipUrl"
        Invoke-WebRequest -Uri $zipUrl -OutFile $zipPath -UseBasicParsing
        Write-Info "解压: $zipPath"
        Expand-Archive -Path $zipPath -DestinationPath $tmpDir -Force
        Remove-Item $zipPath -ErrorAction SilentlyContinue
        # zip 解压后顶层目录形如 WWAutoSong-main
        $inner = Get-ChildItem $tmpDir -Directory | Select-Object -First 1
        if ($inner) { $srcDir = $inner.FullName } else { $srcDir = $tmpDir }
        $cleanup = $true
    }

    # -----------------------------------------------------------------------
    # 覆盖代码（排除用户数据与虚拟环境）
    # -----------------------------------------------------------------------
    Write-Step "覆盖代码文件（保留 config.json / songs / uploads / .venv）"
    $robocopyArgs = @(
        $srcDir, $Root,
        "/E",                             # 复制子目录
        "/XD", ".git", ".venv", "songs", "uploads", "__pycache__", ".idea",
        "/XF", "config.json", "*.pyc", "preview_cache.wav", "play_preview_cache.wav",
        "/NFL", "/NDL", "/NJH", "/NJS"    # 精简输出
    )
    robocopy @robocopyArgs | Out-Null
    $rc = $LASTEXITCODE
    if ($rc -ge 8) {
        throw "覆盖失败（robocopy 退出码 $rc）。"
    }
    Write-Ok "代码已覆盖到最新版本"
}

# ---------------------------------------------------------------------------
# 4. 清理临时目录
# ---------------------------------------------------------------------------
if ($cleanup -and (Test-Path $tmpDir)) {
    Remove-Item $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
}

# ---------------------------------------------------------------------------
# 5. 更新依赖
# ---------------------------------------------------------------------------
if (-not $SkipSync) {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uv) {
        $localUv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
        if (Test-Path $localUv) { $env:Path = "$(Split-Path $localUv);$env:Path"; $uv = Get-Command uv -ErrorAction SilentlyContinue }
    }
    if ($uv) {
        Write-Step "更新依赖（uv sync）"
        & uv sync
        if ($LASTEXITCODE -ne 0) {
            Write-Warn "uv sync 失败（代码已更新，但依赖可能需要手动处理）。"
        } else {
            Write-Ok "依赖已更新"
        }
    } else {
        Write-Warn "未检测到 uv，跳过依赖更新（如需更新依赖请先运行 install.bat）。"
    }
}

# ---------------------------------------------------------------------------
# 完成
# ---------------------------------------------------------------------------
Write-Host ""
Write-Host "======================================================================" -ForegroundColor Green
Write-Host "  更新完成！重新启动：start.bat" -ForegroundColor Green
Write-Host "  （建议更新后运行 verify.bat 自检）" -ForegroundColor Gray
Write-Host "======================================================================" -ForegroundColor Green
