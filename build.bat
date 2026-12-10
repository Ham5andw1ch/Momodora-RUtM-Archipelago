@echo off
rem Run the same Python build entry point used on Linux.
py -3 "%~dp0build.py" %*
exit /b %errorlevel%