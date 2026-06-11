@echo off
cd /d "%~dp0"
pip install python-dotenv --index-url https://pypi.org/simple/ --quiet
python sync.py
pause
