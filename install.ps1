<#
================================================================================
  WWAutoSong 一键安装脚本（Windows / 环境未知的全新电脑）
================================================================================
  用法（在项目根目录运行 PowerShell）：
    .\install.ps1                # 自动检测 GPU，安装全部依赖
    .\install.ps1 -Cpu           # 强制 CPU 版 PyTorch（无 NVIDIA GPU）
    .\install.ps1 -Gpu           # 强制 GPU(CUDA) 版 PyTorch
    .\install.ps1 -SkipFfmpeg    # 跳过 ffmpeg 检测/安装
    .\install.ps1 -NoVerify      # 跳过安装后的依赖导入验证

  环境需求：
    - 操作系统：Windows 10/11（x64 / AMD64）
    - Python：3.11（由 uv 自动下载，无需预装）
    - 包管理器：uv（脚本自动安装）
    - ffmpeg：用于 crepe/autocorr 引擎与人声分离解码（脚本自动安装）
    - NVIDIA GPU（可选）：有则用 CUDA 13.2 版 torch 加速，无则 CPU 版
    - 网络：PyPI（清华镜像）+ PyTorch 官方源 + hf-mirror（Demucs 权重）
================================================================================
#>
param(
    [switch]$Cpu,          # 强制 CPU 版 PyTorch
    [switch]$Gpu,          # 强制 GPU(CUDA) 版 PyTorch
    [switch]$SkipFfmpeg,   # 跳过 ffmpeg 安装
    [switch]$NoVerify      # 跳过安装后验证
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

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
Write-Host "  WWAutoSong 安装向导" -ForegroundColor Magenta
Write-Host "======================================================================" -ForegroundColor Magenta

# ---------------------------------------------------------------------------
# 1. 操作系统 / 架构检查
# ---------------------------------------------------------------------------
Write-Step "检查操作系统与架构"
if ($env:OS -ne "Windows_NT") {
    throw "此程序仅支持 Windows（按键注入 / 管理员提权依赖 Win32 API）。"
}
$arch = $env:PROCESSOR_ARCHITECTURE
Write-Info "系统: Windows_NT  架构: $arch"
if ($arch -ne "AMD64") {
    throw "需要 64 位 Windows（x64 / AMD64），当前架构 $arch 不受支持。"
}

# ---------------------------------------------------------------------------
# 2. 安装 uv
# ---------------------------------------------------------------------------
Write-Step "检查 uv 包管理器"
$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvCmd) {
    Write-Info "未检测到 uv，正在通过官方脚本安装..."
    irm https://astral.sh/uv/install.ps1 | iex
    # 刷新当前会话 PATH（官方脚本默认装到 ~/.local/bin）
    $localBin = Join-Path $env:USERPROFILE ".local\bin"
    if (Test-Path (Join-Path $localBin "uv.exe")) {
        $env:Path = "$localBin;$env:Path"
    }
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uvCmd) {
        throw "uv 安装失败，请手动安装：https://docs.astral.sh/uv/ 或 winget install astral-sh.uv"
    }
    Write-Ok "uv 已安装"
} else {
    Write-Ok "uv 已存在: $($uvCmd.Source)"
}

# ---------------------------------------------------------------------------
# 2.5 配置 uv 镜像（清华 PyPI，加速国内下载）
# ---------------------------------------------------------------------------
Write-Step "配置 uv 镜像（清华 PyPI）"
$uvConfigDir = Join-Path $env:APPDATA "uv"
$uvConfigFile = Join-Path $uvConfigDir "uv.toml"
$mirrorUrl = "https://pypi.tuna.tsinghua.edu.cn/simple"
if (-not (Test-Path $uvConfigDir)) {
    New-Item -ItemType Directory -Path $uvConfigDir -Force | Out-Null
}
$mirrorBlock = @"
[[index]]
url = "$mirrorUrl"
default = true
"@
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
if (Test-Path $uvConfigFile) {
    $existing = [System.IO.File]::ReadAllText($uvConfigFile)
    if (-not $existing.Contains($mirrorUrl)) {
        $merged = $existing.TrimEnd() + "`r`n`r`n" + $mirrorBlock + "`r`n"
        [System.IO.File]::WriteAllText($uvConfigFile, $merged, $utf8NoBom)
        Write-Ok "已追加清华镜像到 uv 全局配置"
    } else {
        Write-Ok "uv 全局镜像已配置"
    }
} else {
    [System.IO.File]::WriteAllText($uvConfigFile, $mirrorBlock + "`r`n", $utf8NoBom)
    Write-Ok "已写入 uv 全局镜像配置（清华 PyPI）"
}

# ---------------------------------------------------------------------------
# 3. 准备 Python 3.11
# ---------------------------------------------------------------------------
Write-Step "准备 Python 3.11（由 uv 自动下载，无需预装）"
& uv python install 3.11
if ($LASTEXITCODE -ne 0) {
    throw "Python 3.11 安装失败，请检查网络（清华 PyPI 镜像 / 代理）。"
}
Write-Ok "Python 3.11 可用"

# ---------------------------------------------------------------------------
# 4. 检测 / 安装 ffmpeg
# ---------------------------------------------------------------------------
if (-not $SkipFfmpeg) {
    Write-Step "检查 ffmpeg"
    $ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if (-not $ffmpegCmd) {
        Write-Info "未检测到 ffmpeg，尝试用 winget 安装（Gyan.FFmpeg）..."
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($winget) {
            winget install --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
            Write-Warn "ffmpeg 已提交安装。若当前终端仍找不到 ffmpeg，请重开终端后重试。"
        } else {
            Write-Warn "未检测到 winget，请手动安装 ffmpeg 并加入 PATH（https://ffmpeg.org/download.html）"
            Write-Warn "ffmpeg 仅用于 crepe/autocorr 引擎与人声分离；默认 basicpitch 引擎可不装。"
        }
    } else {
        Write-Ok "ffmpeg 已存在: $($ffmpegCmd.Source)"
    }
}

# ---------------------------------------------------------------------------
# 5. 检测 NVIDIA GPU，决定 torch 版本（GPU/CUDA 或 CPU）
# ---------------------------------------------------------------------------
Write-Step "检测 NVIDIA GPU"
$hasGpu = $false
$nvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($nvidiaSmi) {
    & nvidia-smi *> $null
    if ($LASTEXITCODE -eq 0) {
        $hasGpu = $true
        Write-Ok "检测到 NVIDIA GPU（CUDA 可用）"
    } else {
        Write-Info "存在 nvidia-smi 但驱动不可用，按无 GPU 处理"
    }
} else {
    Write-Info "未检测到 nvidia-smi，按无 GPU 处理"
}

$useCuda = $false
if ($Gpu) {
    $useCuda = $true
    if (-not $hasGpu) { Write-Warn "已强制 GPU 模式，但未检测到可用 NVIDIA GPU，torch 将回退 CPU 推理" }
} elseif ($Cpu) {
    $useCuda = $false
} else {
    $useCuda = $hasGpu
}
Write-Info "PyTorch 版本: " + $(if ($useCuda) { "CUDA 13.2（GPU 加速）" } else { "CPU" })

# ---------------------------------------------------------------------------
# 6. 若为 CPU 模式，修改 pyproject.toml 移除 CUDA 源
# ---------------------------------------------------------------------------
if (-not $useCuda) {
    Write-Step "配置 CPU 版 PyTorch"
    $pyproject = Join-Path $Root "pyproject.toml"
    if (-not (Test-Path $pyproject)) {
        throw "找不到 pyproject.toml，请确认在项目根目录运行。"
    }
    $backup = "$pyproject.cuda.bak"
    if (-not (Test-Path $backup)) {
        Copy-Item $pyproject $backup
        Write-Info "已备份原配置 -> pyproject.toml.cuda.bak"
    }
    $content = Get-Content $pyproject -Raw -Encoding UTF8
    # 删除 CUDA index 段（含注释）
    $content = [regex]::Replace($content,
        '# PyTorch[^\r\n]*\r?\n\[\[tool\.uv\.index\]\]\r?\nurl = "https://download\.pytorch\.org/whl/cu132"\r?\nname = "pytorch-cu132"\r?\nexplicit = true\r?\n',
        '')
    # 删除 sources 中的 torch 行
    $content = [regex]::Replace($content, 'torch = \{ index = "pytorch-cu132" \}\r?\n', '')
    [System.IO.File]::WriteAllText($pyproject, $content, (New-Object System.Text.UTF8Encoding($false)))
    Write-Ok "已移除 CUDA 源，torch 将走默认源（CPU 版）"
}

# ---------------------------------------------------------------------------
# 7. 同步依赖
# ---------------------------------------------------------------------------
Write-Step "安装依赖（uv sync，首次约 1~3 GB，请耐心等待）"
& uv sync
if ($LASTEXITCODE -ne 0) {
    throw "依赖安装失败。请检查网络连接 / 代理设置后重试。"
}
Write-Ok "依赖安装完成"

# ---------------------------------------------------------------------------
# 8. 验证
# ---------------------------------------------------------------------------
if (-not $NoVerify) {
    Write-Step "验证依赖（首次导入 TensorFlow/PyTorch 会较慢）"
    & uv run python -c "import numpy, fastapi, uvicorn, torch, basic_pitch, tensorflow; print('核心依赖导入 OK')"
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "依赖导入验证失败（不影响安装，但运行前需排查）。"
    } else {
        Write-Ok "核心依赖导入 OK"
    }
}

# ---------------------------------------------------------------------------
# 完成
# ---------------------------------------------------------------------------
Write-Host ""
Write-Host "======================================================================" -ForegroundColor Green
Write-Host "  安装完成！启动方式：" -ForegroundColor Green
Write-Host "    uv run python app.py" -ForegroundColor White
Write-Host "  （启动会请求管理员权限，然后自动打开浏览器进入界面）" -ForegroundColor Gray
Write-Host "======================================================================" -ForegroundColor Green
