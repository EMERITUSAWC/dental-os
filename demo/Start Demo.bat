@echo off
title Dental OS demo
cd /d "%~dp0"
if not exist "python\python.exe" goto unzip
if not exist "app\demo\start_demo.py" goto unzip
set "PYTHONHOME="
set "PYTHONPATH=%~dp0libraries"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
"python\python.exe" "app\demo\start_demo.py" %*
if errorlevel 1 goto failed
exit /b 0

:unzip
echo.
echo The demo needs its other files beside it.
echo Close this window, right-click the zip file, choose Extract All,
echo then double-click Start Demo in the folder that opens.
echo.
pause
exit /b 1

:failed
echo.
echo The demo has stopped. If the lines above do not say what to do, take a picture of this window.
echo.
pause
exit /b 1
