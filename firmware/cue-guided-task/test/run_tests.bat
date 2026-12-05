@echo off
cd /d "%~dp0"
REM MSYS2's own DLLs first: the conda env's Library\bin (put first by
REM host\dev_preflight.ps1) makes cc1plus fail silently with its DLLs.
if exist C:\msys64\ucrt64\bin\g++.exe set "PATH=C:\msys64\ucrt64\bin;%PATH%"
where g++ >nul 2>nul
if errorlevel 1 (
    echo ERROR: g++ not found on PATH. Install MinGW/MSYS2 or run on a machine with g++.
    exit /b 1
)
g++ -std=c++11 -Wall -Wextra -I.. test_task_core.cpp -o test_task_core.exe
if errorlevel 1 exit /b 1
test_task_core.exe
if errorlevel 1 exit /b 1
g++ -std=c++11 -Wall -Wextra -I.. test_line_format.cpp -o test_line_format.exe
if errorlevel 1 exit /b 1
test_line_format.exe
