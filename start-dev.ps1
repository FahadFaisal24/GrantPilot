# Starts GrantPilot locally: FastAPI backend (port 8000) and React UI (port 5173),
# each in its own window, then opens the UI in your browser.
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\start-dev.ps1
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root 'backend'
$web = Join-Path $root 'web'
if (-not (Test-Path (Join-Path $backend '.venv\Scripts\python.exe'))) { Write-Error 'backend\.venv is missing: see README for setup.'; exit 1 }
if (-not (Test-Path (Join-Path $web 'node_modules'))) { Write-Error 'web\node_modules is missing: run npm install in web\ first.'; exit 1 }
Start-Process powershell -WorkingDirectory $backend -ArgumentList '-NoExit', '-Command', '$env:PYTHONIOENCODING=''utf-8''; .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000'
Start-Process powershell -WorkingDirectory $web -ArgumentList '-NoExit', '-Command', 'npx vite --port 5173'
Start-Sleep -Seconds 5
Start-Process 'http://localhost:5173'
