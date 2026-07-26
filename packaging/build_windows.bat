@echo off
REM Build CANalyzer as a standalone Windows executable (onedir bundle).
REM Run on Windows from the project root:  packaging\build_windows.bat [--onefile]
setlocal
cd /d "%~dp0\.."

python -m pip install --quiet pyinstaller

if /I "%~1"=="--onefile" (
    set ONE_FILE=1
    echo ^>^> Building single-file executable...
) else (
    echo ^>^> Building onedir bundle...
)

python -m PyInstaller packaging\canalyzer.spec --distpath dist --workpath build --clean --noconfirm

echo.
echo ^>^> Done. Output in dist\
if /I "%~1"=="--onefile" (
    dir dist\CANalyzer.exe
) else (
    dir dist\CANalyzer\CANalyzer.exe
    echo ^>^> Run dist\CANalyzer\CANalyzer.exe
)
endlocal
