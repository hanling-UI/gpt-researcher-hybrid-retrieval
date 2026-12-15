# Project 1 local demo: seed a sample report, then start the server on 8010.
# Run: .\run_server.bat   (or: powershell -ExecutionPolicy Bypass -File .\run_server.ps1)
param([int]$Port = 8010)

Set-Location $PSScriptRoot
python demo_evidence.py
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Failed to write demo report (data/reports.json).'
    exit 1
}
Write-Host ''
Write-Host "Server:   http://127.0.0.1:$Port"
Write-Host "Evidence: http://127.0.0.1:$Port/evidence/demo_evidence"
Write-Host 'Keep this window open. Press Ctrl+C to stop.'
python -m uvicorn backend.server.app:app --host 127.0.0.1 --port $Port
