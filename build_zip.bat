@echo off
rem build_zip.bat — собрать Target\script.elementum.torrentapi-<version>-rN.zip
rem (dev) или --release для Target\script.elementum.torrentapi-<version>.zip
rem двойным кликом. Только Python-сборка гарантированно устанавливается в Kodi
rem (.NET/PowerShell-сборку Kodi не читает), поэтому здесь Python.
rem %* пробрасывает аргументы: суффикс или --release; без аргумента берётся
rem следующий rN по Target\ — уникальное имя, обход кэшей Kodi по URL zip.
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python not found in PATH. Install Python 3 and retry.
    pause
    exit /b 1
)

python build_zip.py %*
if errorlevel 1 (
    echo.
    echo BUILD FAILED
    pause
    exit /b 1
)

echo.
echo Done. Install the new Target\script.elementum.torrentapi-*.zip in Kodi.
pause
