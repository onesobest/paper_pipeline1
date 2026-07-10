param(
  [switch]$Build,
  [string]$HostName = "127.0.0.1",
  [int]$Port = 5173
)

$ErrorActionPreference = "Stop"
$Workspace = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path $Workspace "frontend"

function Test-Node($Path) {
  if (-not $Path -or -not (Test-Path $Path)) {
    return $false
  }
  try {
    & $Path --version *> $null
    return $LASTEXITCODE -eq 0
  } catch {
    return $false
  }
}

function Resolve-Node {
  $candidates = @()
  if ($env:PAPER_PIPELINE_NODE) {
    $candidates += $env:PAPER_PIPELINE_NODE
  }

  $systemNode = Get-Command node.exe -ErrorAction SilentlyContinue
  if ($systemNode) {
    $candidates += $systemNode.Source
  }

  $codexNode = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe"
  $candidates += $codexNode

  foreach ($candidate in $candidates) {
    if (Test-Node $candidate) {
      return $candidate
    }
  }

  throw "No usable Node.js was found. Install Node.js or set PAPER_PIPELINE_NODE."
}

$Node = Resolve-Node
$Vite = Join-Path $Frontend "node_modules\vite\bin\vite.js"

if (-not (Test-Path $Vite)) {
  throw "Vite is not installed. Run npm install in the frontend directory first."
}

Set-Location $Frontend

if ($Build) {
  & $Node $Vite build
  exit $LASTEXITCODE
}

& $Node $Vite --host $HostName --port $Port
