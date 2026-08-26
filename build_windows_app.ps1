# Run on Windows in PowerShell after activating .venv.
$ErrorActionPreference = 'Stop'
python -m pip install --upgrade pyinstaller
pyinstaller --noconfirm --clean --windowed --name WindowsSystemAgent --add-data "config.ini.example;." desktop_app.py
Write-Host "Built: $PWD\dist\WindowsSystemAgent\WindowsSystemAgent.exe"
