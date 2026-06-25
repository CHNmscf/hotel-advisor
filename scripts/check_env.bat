@echo off
set "OUTPUT=%~dp0..\docs\reports\env_result.txt"
if not exist "%~dp0..\docs\reports" mkdir "%~dp0..\docs\reports"
echo === USER ENV === > "%OUTPUT%"
reg query "HKCU\Environment" >> "%OUTPUT%" 2>&1
echo. >> "%OUTPUT%"
echo === SYSTEM ENV === >> "%OUTPUT%"
reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" >> "%OUTPUT%" 2>&1
echo. >> "%OUTPUT%"
echo === PATH === >> "%OUTPUT%"
echo %PATH% >> "%OUTPUT%"
echo DONE >> "%OUTPUT%"
