@echo off
rem Build the installer. Run from anywhere; it works in the project root.
rem Output: dist\BASA\BASA.exe and dist\installer\BASA-Setup-1.0.0.exe
setlocal
cd /d "%~dp0.."

.venv\Scripts\python tools\get_tessdata.py || goto :fail

rem PyInstaller sometimes cannot delete its old output because a virus scanner is still looking at it: try twice.
call :freeze || (
    echo A file was locked. Waiting 15 seconds and trying once more...
    timeout /t 15 /nobreak >nul
    call :freeze
) || goto :fail

set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=iscc"
"%ISCC%" installer\basa.iss || goto :fail

echo.
echo Built dist\installer\BASA-Setup-1.0.0.exe
exit /b 0

:freeze
if exist build rmdir /s /q build
if exist dist\BASA rmdir /s /q dist\BASA
.venv\Scripts\python -m PyInstaller --noconfirm --clean installer\basa.spec
exit /b %errorlevel%

:fail
echo.
echo BUILD FAILED
exit /b 1
