@echo off
chcp 65001 > nul
echo [1/3] PyInstaller 설치 확인...
pip install -r requirements.txt
echo [2/3] EXE 빌드 시작...
pyinstaller --noconsole --onefile --name "MRI중복처방체크" mri_checker_app.py
echo [3/3] 완료! dist\MRI중복처방체크.exe 파일을 확인하세요.
pause
