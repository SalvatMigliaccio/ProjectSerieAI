@echo off
REM Match-day task: refreshes the absentees and registers M5 with absentees,
REM IN PARALLEL to M1, for the matches kicking off in the next 12 hours.
REM Runs every two hours on match days; idempotent, a match already
REM registered is skipped. See goalmodel/prediction/giorno_partita.py.
call "%~dp0run_task.cmd" giorno_partita
exit /b %ERRORLEVEL%
