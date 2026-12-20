# Start the research UI. For offline review, run demo_evidence.py separately.
# Run: .\run_server.bat   (or: powershell -ExecutionPolicy Bypass -File .\run_server.ps1)
# Logs: console + logs\app.log
Set-Location $PSScriptRoot
python run_server.py
