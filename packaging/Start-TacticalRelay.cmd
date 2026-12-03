@echo off
setlocal
set "BIND_ADDRESS=127.0.0.1"
set "LOCAL_PORT=1145"

"%~dp0WOWSTacticalRelay.exe" --bind "%BIND_ADDRESS%" --port "%LOCAL_PORT%" --allow-plain-transport
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" pause
exit /b %EXIT_CODE%
