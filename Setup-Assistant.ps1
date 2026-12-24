param([ValidateSet('tiny','base','small')][string]$Model='small',[switch]$RepairWake)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Test-Path 'companion\.venv\Scripts\python.exe')) {
  python -m venv companion\.venv
  if ($LASTEXITCODE) {throw 'Install x64 Python 3.13 with venv.'}
}
$python = '.\companion\.venv\Scripts\python.exe'
& $python -B -c "import sys,importlib.util; sys.exit(0 if importlib.util.find_spec('PIL') else 1)"
if ($LASTEXITCODE) {
  & $python -m pip install --only-binary=:all: 'Pillow>=10,<13'
  if ($LASTEXITCODE) {throw 'Screen processing dependency installation failed.'}
}
if ($RepairWake) {
  & $python -B -c "import importlib.util,sys;sys.exit(0 if importlib.util.find_spec('pocketsphinx') else 1)"
  if ($LASTEXITCODE) {
    & $python -m pip install --only-binary=:all: pocketsphinx==5.0.4
    if ($LASTEXITCODE) {throw 'Offline phonetic wake installation failed.'}
  }
  & $python companion/models.py --speech skip
  if ($LASTEXITCODE) {throw 'Wake model repair failed. Run full setup if dependencies are missing.'}
  & $python -B -c "import sys;sys.path.insert(0,'companion');from audio import keyword,Phonetic; keyword(.18).create_stream(); Phonetic(); print('Verified both wake labels')"
  if ($LASTEXITCODE) {throw 'Wake runtime check failed.'}
  return
}
& $python -m pip install --only-binary=:all: -r companion/requirements.txt
if ($LASTEXITCODE) {throw 'Companion dependency installation failed.'}
$env:HF_HUB_DISABLE_XET='1'
$env:HF_HUB_DOWNLOAD_TIMEOUT='120'
& $python companion/models.py --speech $Model
if ($LASTEXITCODE) {throw 'Model setup failed. Retry after checking internet access.'}
& $python companion/assistant.py --check-models --model $Model
if ($LASTEXITCODE) {throw 'Check the original WebP, speech and both wake models.'}
Write-Output "Installed $Model. Run .\Start-Chrona.ps1 and choose the installed model in the tray."
