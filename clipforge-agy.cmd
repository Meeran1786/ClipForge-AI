@echo off
rem ClipForge's own AGY (Antigravity CLI) sign-in, separate from other tools on this PC.
rem   clipforge-agy.cmd           start AGY: the first time it asks you to sign in on Google's page
rem   clipforge-agy.cmd usage     show the quota of the account ClipForge uses
rem   clipforge-agy.cmd /logout   (inside AGY) sign ClipForge's account out
rem The sign-in is kept in data\agy_home (not in git), not in Windows Credential Manager.
rem The values below must match agy_env() in backend\clipforge\ai\providers.py.
setlocal
set "ROOT=%~dp0"
set "AGY=D:\Helios\tools\agy\bin\agy.exe"
set "HOMEDIR=%ROOT%data\agy_home"
if not exist "%AGY%" (
  echo ClipForge: the Antigravity command-line tool was not found at %AGY%
  exit /b 1
)
if not exist "%HOMEDIR%" mkdir "%HOMEDIR%"
set "USERPROFILE=%HOMEDIR%"
set "HOME=%HOMEDIR%"
set "SSH_CONNECTION=127.0.0.1 50000 127.0.0.1 22"
set "SSH_CLIENT=127.0.0.1 50000 22"
set "SSH_TTY=/dev/pts/0"
"%AGY%" %*
