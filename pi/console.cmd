@echo off
rem 재빵소 송출 콘솔 열기 (Windows용). 더블클릭하면 파이에 SSH로 연결해 콘솔을 브라우저에 띄운다.
rem 이 창을 닫거나 Ctrl+C 를 누르면 연결이 끊긴다.
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PORT=8081"
set "REMOTE=8081"
set "SAVED=console-host.txt"
set "URL=http://127.0.0.1:%PORT%/"

if "%~1"=="--wait" goto wait

set "TARGET="
if exist "%SAVED%" set /p TARGET=<"%SAVED%"

:ask
if defined TARGET goto check
echo.
echo 파이의 사용자 이름과 주소를 적어 주세요.
echo   예: pi@raspberrypi.local  또는  pi@10.20.30.40
set /p "TARGET=> "
if not defined TARGET exit /b 1

:check
rem 값을 펼치지 않고 검사한다. 허용한 글자만 있을 때 아래로 내려간다.
set TARGET | findstr /r /x /c:"TARGET=[A-Za-z0-9@._:][A-Za-z0-9@._:-]*" >nul
if errorlevel 1 (
  echo 주소에 쓸 수 없는 글자가 있습니다. 빈칸 없이 사용자@주소 형태로 적어 주세요.
  set "TARGET="
  goto ask
)

echo %TARGET% 에 연결합니다. 이 창을 닫으면 연결이 끊깁니다.
echo 연결되면 브라우저가 열립니다. 열리지 않으면 직접 여세요: %URL%
rem 콘솔이 열릴 때까지 기다렸다가 브라우저를 띄우고, 된 주소를 적어 둔다.
start "" /b cmd /c ""%~f0" --wait %TARGET%"

ssh -N -o ExitOnForwardFailure=yes -o ConnectTimeout=8 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:%PORT%:127.0.0.1:%REMOTE% -- %TARGET%
set "CODE=%ERRORLEVEL%"

echo.
if "%CODE%"=="0" (
  echo 연결을 끊었습니다.
  exit /b 0
)
echo 연결하지 못했거나 연결이 끊겼습니다. (ssh 종료 코드 %CODE%)
echo   - 노트북과 파이가 같은 Wi-Fi인지, 파이가 켜져 있는지 확인하세요.
echo   - 파이의 주소가 바뀌었으면 새 주소를 적어 주세요.
echo   - 이 노트북의 %PORT% 번 포트를 다른 창이 쓰고 있으면 그 창을 닫으세요.
set "ANSWER="
set /p "ANSWER=다시 연결하려면 y, 다른 주소를 적으려면 n, 끝내려면 Enter 를 누르세요: "
if not defined ANSWER exit /b 1
set ANSWER | findstr /i /x /c:"ANSWER=y" >nul && goto ask
set ANSWER | findstr /i /x /c:"ANSWER=n" >nul && goto other
exit /b 1

:other
set "TARGET="
goto ask

:wait
rem ssh 가 뜰 시간을 준 뒤, ssh 가 살아 있는 동안에만 콘솔이 열리기를 기다린다.
ping -n 3 127.0.0.1 >nul
for /l %%i in (1,1,180) do (
  tasklist /fi "imagename eq ssh.exe" /nh 2>nul | find /i "ssh.exe" >nul || exit /b 1
  curl -fs -o nul --max-time 2 "%URL%status.json" && goto opened
  ping -n 2 127.0.0.1 >nul
)
exit /b 1

:opened
>"%SAVED%" echo %~2
start "" "%URL%"
exit /b 0
