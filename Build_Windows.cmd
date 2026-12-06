@echo off
setlocal
cd /d "%~dp0"
set "MODE=onedir"
if /i "%~1"=="onefile" set "MODE=onefile"
if /i "%~1"=="onedir" set "MODE=onedir"
if not "%~1"=="" if /i not "%~1"=="onefile" if /i not "%~1"=="onedir" goto :usage
if not exist ".build_venv\Scripts\python.exe" (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.13 -m venv .build_venv
    ) else (
        python -m venv .build_venv
    )
    if errorlevel 1 goto :fail
)
".build_venv\Scripts\python.exe" -c "import sys,struct; assert sys.version_info[:2]==(3,13) and struct.calcsize('P')==8, 'Python 3.13 x64 required for build'"
if errorlevel 1 goto :fail
".build_venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements-build.txt
if errorlevel 1 goto :fail
".build_venv\Scripts\python.exe" build_windows.py %MODE%
if errorlevel 1 goto :fail
echo.
echo Build and smoke test completed. See dist and build_reports.
pause
exit /b 0
:usage
echo Usage: Build_Windows.cmd [onedir ^| onefile]
:fail
echo.
echo Build failed. Keep the console output and build_reports for diagnosis.
pause
exit /b 1
