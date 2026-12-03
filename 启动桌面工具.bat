@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" if exist "desktop_launcher.py" if exist "src\wows_training\app.py" (
    start "" ".venv\Scripts\pythonw.exe" "desktop_launcher.py" %*
    exit /b
)

if exist "WOWSTraining.exe" (
    start "" "WOWSTraining.exe" %*
    exit /b
)

set "WOWS_BUILD_VERSION="
if exist "pyproject.toml" for /f "tokens=3" %%V in ('findstr /b /c:"version = " "pyproject.toml"') do set "WOWS_BUILD_VERSION=%%~V"
if defined WOWS_BUILD_VERSION if exist "dist\WOWSTraining-%WOWS_BUILD_VERSION%\WOWSTraining.exe" (
    start "" "dist\WOWSTraining-%WOWS_BUILD_VERSION%\WOWSTraining.exe" %*
    exit /b
)

echo WOWS Training environment missing. Use the project .venv or the matching desktop build.
exit /b 1
