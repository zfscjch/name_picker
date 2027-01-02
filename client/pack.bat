@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo 开始打包
echo 生成versionfile.txt
python create_versionfile.py

echo 调用 pyinstaller
pyinstaller name_picker.spec --noconfirm

echo 打包为 dist\name_picker.zip
cd /d "%~dp0dist"
if exist "name_picker.zip" del /f /q "name_picker.zip"
tar -cf "name_picker.zip" --format=zip "name_picker"

pause