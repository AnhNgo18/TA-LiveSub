@echo off
rem ============================================================
rem  Tao file cai dat TA-LiveSub Server (may chay model trong mang nha).
rem  Can chay build.bat it nhat mot lan truoc (tao tools\, .venv-build, build\icon.ico).
rem  Ket qua: Output\TA-LiveSub-Server-Setup-1.3.1.exe
rem  Server dung moi truong Python rieng (.venv-server): co onnxruntime-directml de quet chu bang card do hoa.
rem ============================================================
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if not exist .venv-build\Scripts\python.exe goto :need_build
if not exist tools\inno\ISCC.exe goto :need_build
if not exist build\icon.ico goto :need_build
if not exist tools\tessdata\vie.traineddata goto :need_build

echo.
echo [1/3] Thu vien cho server (.venv-server)...
if not exist .venv-server\Scripts\python.exe (
  tools\python\python.exe -m venv .venv-server || goto :fail
)
.venv-server\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements-server.txt || goto :fail

echo.
echo [2/3] Dong goi server (PyInstaller)...
.venv-server\Scripts\python.exe -m PyInstaller --noconfirm --clean TA-LiveSub-Server.spec || goto :fail
.venv-server\Scripts\python.exe scripts\collect_licenses.py dist\TA-LiveSub-Server || goto :fail

echo.
echo [3/3] Tao file cai dat (Inno Setup)...
tools\inno\ISCC.exe /Q installer-server.iss || goto :fail

echo.
echo  XONG! File cai dat nam trong thu muc Output.
exit /b 0

:need_build
echo Chua co cong cu dong goi: chay build.bat truoc mot lan.
exit /b 1

:fail
echo.
echo  CO LOI o buoc tren. Chup man hinh cua so nay gui cho Claude.
exit /b 1
