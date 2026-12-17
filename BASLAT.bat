@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Selcuk Universitesi CAP/YDP Ogrenci Takip Otomasyonu baslatiliyor...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8080"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 server.py
) else (
  python server.py
)
pause
