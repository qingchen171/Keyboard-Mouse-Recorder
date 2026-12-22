@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0KeyboardMouseRecorder.exe" goto packaged
where py.exe >nul 2>&1
if errorlevel 1 goto usepython
py -3 "%~dp0GameLineMacro.py"
goto done
:usepython
python "%~dp0GameLineMacro.py"
goto done
:packaged
powershell.exe -NoProfile -File "%~dp0Launch.ps1"
:done
if errorlevel 1 pause
