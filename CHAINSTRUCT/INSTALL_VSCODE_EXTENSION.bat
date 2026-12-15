@echo off
py "%~dp0INSTALL_VSCODE_EXTENSION.py"
if errorlevel 1 (
    echo.
    echo The CHAINSTRUCT VS Code extension could not be installed.
    pause
    exit /b 1
)
echo.
pause
