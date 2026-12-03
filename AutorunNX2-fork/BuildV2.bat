@echo off
setlocal
cd /d "%~dp0"
set "RC=1"
set "DKP=C:\devkitPro"
if defined DEVKITPRO if exist "%DEVKITPRO%\msys2\usr\bin\bash.exe" set "DKP=%DEVKITPRO%"
echo Autorun NX2 V2 incremental NRO + PE DLL build
rem Regular MSYS2 provides the native GCC used to build Wine host tools.
rem Override NX2_PE_BASH if MSYS2 is installed elsewhere.
if not defined NX2_PE_BASH if exist "C:\msys64\usr\bin\bash.exe" set "NX2_PE_BASH=C:\msys64\usr\bin\bash.exe"
echo Build started > nx2-v2-build.log
if not exist "%DKP%\msys2\usr\bin\bash.exe" (
    echo Missing devkitPro MSYS2 bash at "%DKP%\msys2\usr\bin\bash.exe"
    echo Missing devkitPro MSYS2 bash at "%DKP%\msys2\usr\bin\bash.exe" >> nx2-v2-build.log
    goto done
)
set "DEVKITPRO=%DKP%"
set "MSYSTEM=MSYS"
set "CHERE_INVOKING=1"
"%DKP%\msys2\usr\bin\bash.exe" -c "set -o pipefail; bash nx2/build-v2.sh 2>&1 | tee -a nx2-v2-build.log"
set "RC=%ERRORLEVEL%"
:done
echo.
if "%RC%"=="0" (echo Build succeeded.) else (echo Build failed with exit code %RC%.)
echo Log: %CD%\nx2-v2-build.log
if "%RC%"=="0" echo Release: %CD%\ReleaseV2\switch\AutorunV2
pause
exit /b %RC%
