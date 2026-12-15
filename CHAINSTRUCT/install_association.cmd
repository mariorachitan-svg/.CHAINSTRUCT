@echo off
py "%~dp0install_association.py"
if errorlevel 1 (
    echo Could not install the CHAINSTRUCT file association.
    pause
    exit /b 1
)
echo .CHAINSTRUCT files will now open when double-clicked.
pause
