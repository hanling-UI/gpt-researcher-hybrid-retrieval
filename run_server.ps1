# Project 1 local demo: seed a sample report, then start the server on 8010.
# Run: .\run_server.bat   (or: powershell -ExecutionPolicy Bypass -File .\run_server.ps1)
# Logs: console + logs\server.log
Set-Location $PSScriptRoot
python run_server.py
