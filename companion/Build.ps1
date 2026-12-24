param([string]$Mode='development',[string]$Version='1.0.0',[string]$WebOrigin,[string]$ApiOrigin,[string]$Repository)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = '.\.venv\Scripts\python.exe'
New-Item -ItemType Directory -Force -Path build | Out-Null
@{mode=$Mode; version=$Version; CHRONA_WEB_ORIGIN=$WebOrigin; CHRONA_ASSISTANT_API=$ApiOrigin; repository=$Repository} | ConvertTo-Json | Set-Content build/distribution.json -Encoding UTF8
& $python -c "from PIL import Image; Image.open('CHRONA.webp').save('build/chrona.ico',format='ICO')"
if ($LASTEXITCODE) { throw 'Could not package logo' }
& $python -m PyInstaller --icon build/chrona.ico --add-data 'build/distribution.json;.' --collect-all sentencepiece --noconfirm --onedir --console --hide-console hide-early --name ChronaAssistant --specpath . `
  --add-data 'CHRONA.webp;.' --collect-all sherpa_onnx --collect-all pocketsphinx --add-data 'wake.dict;.' --add-data 'wake.list;.' --hidden-import win32com.client `
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all soxr --collect-all _sounddevice_data `
  --collect-binaries onnxruntime --collect-all unidecode --hidden-import win32timezone --hidden-import PySide6.QtMultimedia `
  --exclude-module torch --exclude-module tensorflow --exclude-module PySide6.QtWebEngineCore assistant.py
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed' }
$folder = Resolve-Path '.\dist\ChronaAssistant'
$check = Start-Process -FilePath "$folder\ChronaAssistant.exe" -ArgumentList '--check' -WindowStyle Hidden -Wait -PassThru
if ($check.ExitCode -ne 0) { throw 'Packaged WebP decode or startup failed' }
Write-Output "Verified $folder\ChronaAssistant.exe"
