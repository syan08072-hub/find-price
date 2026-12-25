@echo off
setlocal
cd /d "%~dp0"
echo Stopping old web service...
call stop_web.bat
timeout /t 1 /nobreak >nul
call run_web.bat %*
endlocal
