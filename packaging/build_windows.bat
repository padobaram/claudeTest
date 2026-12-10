@echo off
rem Windows에서 설치 묶음을 만든다. 이 파일을 두 번 누르거나 명령 창에서 실행한다.
chcp 65001 >nul
cd /d "%~dp0.."
python -m pip install --upgrade pyinstaller || goto :error
python -m pip install . || goto :error
python packaging\build.py %* || goto :error
echo.
echo 완료. dist 폴더를 확인하세요.
pause
exit /b 0
:error
echo.
echo 실패했습니다. 위의 오류 내용을 확인하세요.
pause
exit /b 1
