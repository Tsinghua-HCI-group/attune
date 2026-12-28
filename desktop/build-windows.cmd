@echo off
setlocal
cd /d "%~dp0.."
py -3.11 -m venv .venv-desktop || goto failed
set "PY=.venv-desktop\Scripts\python.exe"
"%PY%" -m pip install -r desktop\requirements.txt || goto failed
call npm ci --prefix desktop --ignore-scripts || goto failed
"%PY%" desktop\freeze.py || goto failed
node desktop\package.mjs || goto failed
"%PY%" desktop\release.py || goto failed
echo Ready: dist\Attune-Windows-x64.zip
pause
exit /b 0
:failed
echo Build failed. Check Python 3.11 x64, Node.js 24 x64 and the log above.
pause
exit /b 1
