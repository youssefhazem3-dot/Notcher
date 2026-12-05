$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$modelsDir = Join-Path $root "assets\models"
$piperDir = Join-Path $modelsDir "piper"
New-Item -ItemType Directory -Force -Path $modelsDir, $piperDir | Out-Null

$downloads = @(
    @{
        url  = "https://huggingface.co/fastrtc/kokoro-onnx/resolve/main/voices-v1.0.bin"
        dest = Join-Path $modelsDir "voices-v1.0.bin"
        name = "Kokoro-82M voice pack (~27 MB)"
    },
    @{
        url  = "https://huggingface.co/fastrtc/kokoro-onnx/resolve/main/kokoro-v1.0.onnx"
        dest = Join-Path $modelsDir "kokoro-v1.0.onnx"
        name = "Kokoro-82M ONNX model (~310 MB)"
    },
    @{
        url  = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx.json"
        dest = Join-Path $piperDir "ar_JO-kareem-medium.onnx.json"
        name = "Piper Arabic (Kareem) config"
    },
    @{
        url  = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx"
        dest = Join-Path $piperDir "ar_JO-kareem-medium.onnx"
        name = "Piper Arabic (Kareem) ONNX model (~63 MB)"
    }
)

foreach ($d in $downloads) {
    if ((Test-Path $d.dest) -and ((Get-Item $d.dest).Length -gt 1024)) {
        Write-Output "Already present: $($d.name)"
        continue
    }
    Write-Output "Downloading $($d.name)..."
    curl.exe -4 -L --fail --connect-timeout 20 --silent --show-error -o $d.dest $d.url
    $mb = [math]::Round((Get-Item $d.dest).Length / 1MB, 1)
    Write-Output "  Saved -> $($d.dest) ($mb MB)"
}
Write-Output "LOCAL_MODELS_READY"
