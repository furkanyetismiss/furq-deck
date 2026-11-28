@echo off
REM PC Deck sunucusunu pencere acmadan baslatir. Baslangica eklemek icin: Win+R -> shell:startup -> bu dosyanin kisayolunu oraya koy.
cd /d "%~dp0server"
start "" ".venv\Scripts\pythonw.exe" run.py
