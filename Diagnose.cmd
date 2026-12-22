@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0KeyboardMouseRecorder.exe" goto packaged
where py.exe >nul 2>&1
if errorlevel 1 goto usepython
py -3 "%~dp0GameLineMacro.py" --self-test
goto done
:usepython
python "%~dp0GameLineMacro.py" --self-test
goto done
:packaged
powershell.exe -NoProfile -File "%~dp0Launch.ps1" -SelfTest
:done
if errorlevel 1 (
  echo Self-test failed. Check the application logs.
) else (
  echo Check the timestamp and hooks_ready in "%LOCALAPPDATA%\GameLineMacro\self-test.json".
)
pause
