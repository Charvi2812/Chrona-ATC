param([switch]$NoBrowser,[switch]$Packaged)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
function Test-ChronaPort([int]$Port) {
  $c = [Net.Sockets.TcpClient]::new()
  try { $c.Connect('localhost',$Port); return $true }
  catch { return $false }
  finally { $c.Dispose() }
}
function Wait-ChronaUrl([string]$Url,[string]$Pattern,[int]$Seconds) {
  $end=(Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $end) {
    try {
      $response=Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 10
      if ($response.StatusCode -eq 200 -and $response.Content -match $Pattern) {return}
    } catch {}
    Start-Sleep -Milliseconds 700
  }
  throw "No compatible Chrona service at $Url. Check the port owner and service logs."
}
$exe = Join-Path $PSScriptRoot 'companion\.venv\Scripts\pythonw.exe'
if ($Packaged) { $exe = Join-Path $PSScriptRoot 'companion\dist\ChronaAssistant\ChronaAssistant.exe' }
if (!(Test-Path $exe)) {throw 'Run Setup-Assistant.ps1 first. Build.ps1 is required for -Packaged.'}
if (!$Packaged) {
  & .\companion\.venv\Scripts\python.exe -B -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('PIL') else 1)"
  if ($LASTEXITCODE) {
    & .\companion\.venv\Scripts\python.exe -m pip install --only-binary=:all: 'Pillow>=10,<13'
    if ($LASTEXITCODE) {throw 'Run Setup-Assistant.ps1 to install Pillow.'}
  }
}
$keywords = Join-Path $env:LOCALAPPDATA 'Chrona\Assistant\models\wake\keywords.txt'
if (!(Test-Path $keywords) -or !(Select-String -Path $keywords -SimpleMatch '@HEY_ATC' -Quiet) -or !(Select-String -Path $keywords -SimpleMatch '@HEY_CHRONA' -Quiet)) {
  & "$PSScriptRoot\Setup-Assistant.ps1" -RepairWake
}
if (!(Test-ChronaPort 8000)) {
  $backendPython = (Get-Command python.exe).Source
  if (Test-Path 'backend-python\.venv\Scripts\python.exe') {
    $backendPython = (Resolve-Path 'backend-python\.venv\Scripts\python.exe').Path
  }
  Start-Process -FilePath $backendPython -WorkingDirectory (Resolve-Path 'backend-python').Path -WindowStyle Hidden -ArgumentList '-m','uvicorn','main:app','--host','127.0.0.1','--port','8000'
}
Wait-ChronaUrl 'http://127.0.0.1:8000/openapi.json' 'Selection' 35
if (!(Test-ChronaPort 3000)) {
  Start-Process -FilePath npm.cmd -WorkingDirectory (Resolve-Path 'frontend-next').Path -WindowStyle Hidden -ArgumentList 'run','dev'
}
Wait-ChronaUrl 'http://localhost:3000/' 'Chrona ATC' 90
if ($Packaged) {
  Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden
} else {
  Start-Process -FilePath $exe -ArgumentList 'assistant.py' -WorkingDirectory (Resolve-Path 'companion').Path -WindowStyle Hidden
}
if (!$NoBrowser) { Start-Process 'http://localhost:3000' }
