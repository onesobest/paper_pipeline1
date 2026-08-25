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
    & $Path -c "import sys, pypdf; print(sys.version); print(pypdf.__version__)" *> $null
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
  $candidates += Join-Path $Workspace ".venv_paperline\Scripts\python.exe"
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

  throw "No Python environment with pypdf was found. Use .venv_paperline, install requirements.txt, or set PAPER_PIPELINE_PYTHON."
}

$Python = Resolve-Python
Set-Location $Workspace

& $Python -c "import sys, pypdf; print('Python:', sys.executable); print('pypdf:', pypdf.__version__)"
if ($LASTEXITCODE -ne 0) {
  throw "The selected Python environment cannot import pypdf."
}

if ($Test) {
  & $Python -B -m unittest discover -s tests
  exit $LASTEXITCODE
}

& $Python -B web_app.py --host $HostName --port $Port
