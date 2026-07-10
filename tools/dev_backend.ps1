param(
  [switch]$Test,
  [string]$HostName = "127.0.0.1",
  [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$Workspace = Split-Path -Parent $PSScriptRoot

function Test-Python($Path) {
  if (-not $Path -or -not (Test-Path $Path)) {
    return $false
  }
  try {
    & $Path -c "import sys; print(sys.version)" *> $null
    return $LASTEXITCODE -eq 0
  } catch {
    return $false
  }
}

function Resolve-Python {
  $candidates = @()
  if ($env:PAPER_PIPELINE_PYTHON) {
    $candidates += $env:PAPER_PIPELINE_PYTHON
  }
  $candidates += Join-Path $Workspace ".venv\Scripts\python.exe"

  $systemPython = Get-Command python.exe -ErrorAction SilentlyContinue
  if ($systemPython) {
    $candidates += $systemPython.Source
  }

  $codexPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
  $candidates += $codexPython

  foreach ($candidate in $candidates) {
    if (Test-Python $candidate) {
      return $candidate
    }
  }

  throw "No usable Python was found. Install Python 3, recreate .venv, or set PAPER_PIPELINE_PYTHON."
}

$Python = Resolve-Python
$VenvSitePackages = Join-Path $Workspace ".venv\Lib\site-packages"
if (Test-Path $VenvSitePackages) {
  if ($env:PYTHONPATH) {
    $env:PYTHONPATH = "$VenvSitePackages;$env:PYTHONPATH"
  } else {
    $env:PYTHONPATH = $VenvSitePackages
  }
}
Set-Location $Workspace

if ($Test) {
  & $Python -B -m unittest discover -s tests
  exit $LASTEXITCODE
}

& $Python -B web_app.py --host $HostName --port $Port
