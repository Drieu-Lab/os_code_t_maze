@echo off
REM ============================================================================
REM start_records.bat  -  Launch the Records Manager, optionally with an
REM   experimenter profile (each person's desktop shortcut uses one):
REM       start_records.bat --profile GY
REM   Without --profile it uses the shared folders and shows "No profile".
REM   See docs/decisions/0319.
REM
REM   PREREQUISITE: run from an Anaconda Prompt with the rig's conda env
REM                 activated (conda activate drieu_t_maze), like start_rig.bat.
REM ============================================================================

setlocal
cd /d "%~dp0"

REM A profile only ever comes from this command line, never from the shell.
set "TMAZE_EXPERIMENTER_PROFILE="
if "%~1"=="" goto args_done
if /i not "%~1"=="--profile" (
    echo.
    echo ERROR: unknown option %1. Use: start_records.bat [--profile INITIALS]
    echo.
    pause
    exit /b 1
)
if "%~2"=="" (
    echo.
    echo ERROR: --profile needs the experimenter's initials, e.g. --profile GY
    echo.
    pause
    exit /b 1
)
set "TMAZE_EXPERIMENTER_PROFILE=%~2"
:args_done

python -c "import tmaze" 1>nul 2>nul
if errorlevel 1 (
    echo.
    echo ERROR: the 'tmaze' package is not importable with the current python.
    echo Activate the env first:  conda activate drieu_t_maze
    echo.
    pause
    exit /b 1
)

REM The dev copy must not start without its isolation settings (ADR-0260).
python -c "from tmaze.core.records.animals import dev_isolation_problem as p; m = p(); m and print(m); raise SystemExit(1 if m else 0)"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

REM A named experimenter profile must load before the window opens (ADR-0319).
python -c "from tmaze.paths import experimenter_profile_problem as p; m = p(); m and print(m); raise SystemExit(1 if m else 0)"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

start "Records Manager" python -m tmaze.ui.records_manager

endlocal
