@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1
echo ============================================
echo   C Drive Migration Script
echo   Please close: Chrome, NetEase Music, IDEA/PyCharm/DataGrip
echo ============================================
echo.
echo Press any key to start...
pause >nul

echo.
echo [1/6] Cleaning MuMu leftovers...
if exist "C:\Users\MSCF\.MUMUVMM" rmdir /S /Q "C:\Users\MSCF\.MUMUVMM"
if exist "C:\Users\MSCF\.Ld9VirtualBox" rmdir /S /Q "C:\Users\MSCF\.Ld9VirtualBox"
if exist "C:\Users\MSCF\AppData\Local\MuMuNxDevice" rmdir /S /Q "C:\Users\MSCF\AppData\Local\MuMuNxDevice"
echo [1/6] DONE - MuMu cleaned
echo.

echo [2/6] Migrating Maven repository to E:\maven-repo ...
if not exist "E:\maven-repo" mkdir "E:\maven-repo"
if exist "C:\Users\MSCF\.m2\repository" (
    xcopy "C:\Users\MSCF\.m2\repository" "E:\maven-repo" /E /H /I /Y /Q
    rmdir /S /Q "C:\Users\MSCF\.m2\repository"
)
echo ^<?xml version="1.0" encoding="UTF-8"?^> > "C:\Users\MSCF\.m2\settings.xml"
echo ^<settings^> >> "C:\Users\MSCF\.m2\settings.xml"
echo   ^<localRepository^>E:\maven-repo^</localRepository^> >> "C:\Users\MSCF\.m2\settings.xml"
echo   ^<mirrors^> >> "C:\Users\MSCF\.m2\settings.xml"
echo     ^<mirror^> >> "C:\Users\MSCF\.m2\settings.xml"
echo       ^<id^>aliyun^</id^> >> "C:\Users\MSCF\.m2\settings.xml"
echo       ^<mirrorOf^>central^</mirrorOf^> >> "C:\Users\MSCF\.m2\settings.xml"
echo       ^<name^>Aliyun Maven^</name^> >> "C:\Users\MSCF\.m2\settings.xml"
echo       ^<url^>https://maven.aliyun.com/repository/central^</url^> >> "C:\Users\MSCF\.m2\settings.xml"
echo     ^</mirror^> >> "C:\Users\MSCF\.m2\settings.xml"
echo   ^</mirrors^> >> "C:\Users\MSCF\.m2\settings.xml"
echo ^</settings^> >> "C:\Users\MSCF\.m2\settings.xml"
echo [2/6] DONE - Maven migrated
echo.

echo [3/6] Migrating npm cache to E:\npm-cache ...
if not exist "E:\npm-cache" mkdir "E:\npm-cache"
call npm config set cache E:\npm-cache --global 2>nul
if exist "C:\Users\MSCF\AppData\Local\npm-cache" rmdir /S /Q "C:\Users\MSCF\AppData\Local\npm-cache"
echo [3/6] DONE - npm cache migrated
echo.

echo [4/6] Migrating JetBrains cache to E:\AppCache\JetBrains ...
if not exist "E:\AppCache" mkdir "E:\AppCache"
set JB_SRC=C:\Users\MSCF\AppData\Local\JetBrains
set JB_DST=E:\AppCache\JetBrains
if exist "!JB_SRC!" (
    if not exist "!JB_DST!" xcopy "!JB_SRC!" "!JB_DST!" /E /H /I /Y /Q
    rmdir /S /Q "!JB_SRC!" 2>nul
    mklink /D "!JB_SRC!" "!JB_DST!"
)
echo [4/6] DONE - JetBrains migrated
echo.

echo [5/6] Migrating Chrome data to E:\AppCache\Google ...
set GG_SRC=C:\Users\MSCF\AppData\Local\Google
set GG_DST=E:\AppCache\Google
if exist "!GG_SRC!" (
    if not exist "!GG_DST!" xcopy "!GG_SRC!" "!GG_DST!" /E /H /I /Y /Q
    rmdir /S /Q "!GG_SRC!" 2>nul
    mklink /D "!GG_SRC!" "!GG_DST!"
)
echo [5/6] DONE - Chrome migrated
echo.

echo [6/6] Migrating NetEase Music cache to E:\AppCache\NetEase ...
set NE_SRC=C:\Users\MSCF\AppData\Local\NetEase
set NE_DST=E:\AppCache\NetEase
if exist "!NE_SRC!" (
    if not exist "!NE_DST!" xcopy "!NE_SRC!" "!NE_DST!" /E /H /I /Y /Q
    rmdir /S /Q "!NE_SRC!" 2>nul
    mklink /D "!NE_SRC!" "!NE_DST!"
)
echo [6/6] DONE - NetEase migrated
echo.

echo Cleaning temp files on Desktop...
del /Q "C:\Users\MSCF\Desktop\~$*" 2>nul
del /Q "C:\Users\MSCF\Desktop\~WRL*" 2>nul

if exist "C:\Users\MSCF\java_error_in_idea64.hprof" (
    echo Deleting IDEA crash dump (~2GB)...
    del /Q "C:\Users\MSCF\java_error_in_idea64.hprof"
)

echo.
echo ============================================
echo   ALL DONE!
echo ============================================
echo.
echo   E:\maven-repo         - Maven repository
echo   E:\npm-cache           - npm cache
echo   E:\AppCache\JetBrains  - JetBrains IDE cache
echo   E:\AppCache\Google     - Chrome data
echo   E:\AppCache\NetEase    - NetEase Music cache
echo.
echo   Env var to set later (if using Ollama):
echo     OLLAMA_MODELS = E:\ollama\models
echo.
echo Press any key to exit...
pause >nul
