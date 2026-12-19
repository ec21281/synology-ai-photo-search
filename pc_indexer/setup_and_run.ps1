param(
    [Parameter(Mandatory = $true)]
    [string]$PhotosRoot,

    [Parameter(Mandatory = $true)]
    [string]$NasUrl,

    [Parameter(Mandatory = $true)]
    [string]$ApiKey,

    [switch]$UseDirectML,
    [switch]$UseCuda
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $ScriptDir ".venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Host "[1/3] Python 가상환경 생성 중..." -ForegroundColor Cyan
    python -m venv $VenvDir
    & $PythonExe -m pip install --upgrade pip
    & $PythonExe -m pip install -r (Join-Path $ScriptDir "requirements.txt")
    if ($UseDirectML) {
        Write-Host "Windows GPU(DirectML) 가속 패키지 설치 중..." -ForegroundColor Cyan
        & $PythonExe -m pip uninstall -y onnxruntime
        & $PythonExe -m pip install onnxruntime-directml
    } elseif ($UseCuda) {
        Write-Host "NVIDIA CUDA GPU 가속 패키지 설치 중..." -ForegroundColor Cyan
        & $PythonExe -m pip uninstall -y onnxruntime
        & $PythonExe -m pip install onnxruntime-gpu
    }
}

$Device = "cpu"
if ($UseDirectML) { $Device = "dml" }
elseif ($UseCuda) { $Device = "cuda" }

Write-Host "[2/3] PC bulk indexer starting (device=$Device)..." -ForegroundColor Green
& $PythonExe (Join-Path $ScriptDir "run.py") `
    --photos-root $PhotosRoot `
    --nas-url $NasUrl `
    --api-key $ApiKey `
    --device $Device

if ($LASTEXITCODE -ne 0) {
    Write-Host "Exited with code $LASTEXITCODE" -ForegroundColor Red
}
