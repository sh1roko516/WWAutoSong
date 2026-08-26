<#
================================================================================
  WWAutoSong 环境自检脚本
  用法：.\verify.ps1     （或双击 verify.bat）
================================================================================
#>
param()

$Root = $PSScriptRoot
Set-Location $Root
$ErrorActionPreference = "Continue"

$script:results = @()
function Add-Result([string]$Name, [string]$Status, [string]$Detail = "") {
    $script:results += [pscustomobject]@{ Name = $Name; Status = $Status; Detail = $Detail }
    $color = switch ($Status) { "OK" { "Green" } "WARN" { "Yellow" } default { "Red" } }
    $mark  = switch ($Status) { "OK" { "[ OK ]" } "WARN" { "[WARN]" } default { "[FAIL]" } }
    Write-Host ("  {0} {1}" -f $mark, $Name) -ForegroundColor $color
    if ($Detail) { Write-Host ("        {0}" -f $Detail) -ForegroundColor DarkGray }
}

Write-Host ""
Write-Host "======================================================================" -ForegroundColor Magenta
Write-Host "  WWAutoSong 环境自检" -ForegroundColor Magenta
Write-Host "======================================================================" -ForegroundColor Magenta

# ---- 定位 uv（可能在 ~/.local/bin，尚未进 PATH） ----
$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    $localUv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path $localUv) {
        $env:Path = "$(Split-Path $localUv);$env:Path"
        $uv = Get-Command uv -ErrorAction SilentlyContinue
    }
}
$uvOk = [bool]$uv

# ---- 1. 操作系统 / 架构 ----
$os = $env:OS
$arch = $env:PROCESSOR_ARCHITECTURE
if ($os -eq "Windows_NT" -and $arch -eq "AMD64") {
    Add-Result "操作系统" "OK" "Windows_NT / $arch"
} else {
    Add-Result "操作系统" "FAIL" "需要 Windows x64(AMD64)，当前 $os / $arch"
}

# ---- 2. uv ----
if ($uvOk) {
    $ver = (& uv --version) 2>$null
    Add-Result "uv 包管理器" "OK" $ver
} else {
    Add-Result "uv 包管理器" "FAIL" "未检测到 uv，请先运行 install.bat"
}

# ---- 3. Python（.venv） ----
if ($uvOk) {
    $pyVer = (& uv run python --version) 2>&1
    if ($LASTEXITCODE -eq 0) {
        Add-Result "Python（.venv）" "OK" $pyVer
    } else {
        Add-Result "Python（.venv）" "FAIL" "依赖未安装或 .venv 缺失，请运行 install.bat"
    }
} else {
    Add-Result "Python（.venv）" "FAIL" "未检测到 uv"
}

# ---- 4. ffmpeg ----
$ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ff) {
    Add-Result "ffmpeg" "OK" $ff.Source
} else {
    Add-Result "ffmpeg" "WARN" "未检测到（默认 basicpitch 引擎不需要；crepe/autocorr/人声分离需要）"
}

# ---- 5. NVIDIA GPU ----
$nvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($nvidiaSmi) {
    & nvidia-smi *> $null
    if ($LASTEXITCODE -eq 0) {
        Add-Result "NVIDIA GPU" "OK" "检测到 CUDA 设备"
    } else {
        Add-Result "NVIDIA GPU" "WARN" "nvidia-smi 存在但驱动不可用（torch 将用 CPU）"
    }
} else {
    Add-Result "NVIDIA GPU" "WARN" "未检测到（使用 CPU 推理）"
}

# ---- 6. 核心依赖导入 ----
if ($uvOk -and (Test-Path ".venv")) {
    $tmpPy = Join-Path $env:TEMP "wwautosong_verify_deps.py"
    @'
import importlib
mods = ["numpy", "fastapi", "uvicorn", "torch", "tensorflow", "basic_pitch"]
for m in mods:
    try:
        importlib.import_module(m)
        print(f"{m}: OK", flush=True)
    except Exception as e:
        print(f"{m}: FAIL ({type(e).__name__}: {e})", flush=True)
'@ | Set-Content $tmpPy -Encoding UTF8
    $depOut = & uv run python $tmpPy 2>$null
    Remove-Item $tmpPy -ErrorAction SilentlyContinue
    foreach ($line in $depOut) {
        if ($line -match '^([^:]+): (OK|FAIL.*)$') {
            $mod = $matches[1]
            $st  = $matches[2]
            if ($st -eq "OK") { Add-Result "依赖 $mod" "OK" "" }
            else              { Add-Result "依赖 $mod" "FAIL" $st }
        }
    }
} elseif (-not $uvOk) {
    Add-Result "核心依赖" "FAIL" "未检测到 uv"
} else {
    Add-Result "核心依赖" "FAIL" ".venv 不存在，请运行 install.bat"
}

# ---- 7. 资源文件 ----
$wavs = Get-ChildItem "wwautosong\assets\wavs\*.wav" -ErrorAction SilentlyContinue
if ($wavs.Count -eq 21) {
    Add-Result "古琴采样（assets/wavs）" "OK" "$($wavs.Count) 个 wav"
} elseif ($wavs.Count -gt 0) {
    Add-Result "古琴采样（assets/wavs）" "WARN" "只有 $($wavs.Count) 个（应为 21）"
} else {
    Add-Result "古琴采样（assets/wavs）" "FAIL" "缺失采样文件"
}

$webMissing = @()
foreach ($f in @("wwautosong\web\index.html", "wwautosong\web\app.js", "wwautosong\web\style.css")) {
    if (-not (Test-Path $f)) { $webMissing += $f }
}
if ($webMissing.Count -eq 0) {
    Add-Result "前端文件（web/）" "OK" "3 个文件齐全"
} else {
    Add-Result "前端文件（web/）" "FAIL" "缺失: $($webMissing -join ', ')"
}

# ---- 8. 端口 8765 ----
$portBusy = netstat -ano | Select-String ":8765\s+.*LISTENING"
if ($portBusy) {
    Add-Result "端口 8765" "WARN" "已被占用（可能是上一个实例仍在运行）"
} else {
    Add-Result "端口 8765" "OK" "空闲"
}

# ---- 9. 汇总 ----
Write-Host ""
$ok   = @($script:results | Where-Object Status -eq "OK").Count
$warn = @($script:results | Where-Object Status -eq "WARN").Count
$fail = @($script:results | Where-Object Status -eq "FAIL").Count
Write-Host "----------------------------------------------------------------------" -ForegroundColor Gray
Write-Host ("  通过 {0} 项 / 警告 {1} 项 / 失败 {2} 项" -f $ok, $warn, $fail) -ForegroundColor Yellow
if ($fail -gt 0) {
    Write-Host "  存在失败项：请先运行 install.bat 安装依赖。" -ForegroundColor Red
} elseif ($warn -gt 0) {
    Write-Host "  存在警告项：通常不影响默认（basicpitch）流程。" -ForegroundColor Yellow
} else {
    Write-Host "  一切就绪：运行 start.bat 启动程序。" -ForegroundColor Green
}
Write-Host "======================================================================" -ForegroundColor Magenta
