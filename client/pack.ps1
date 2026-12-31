chcp 65001 >nul
Set-Location ./
Write-Host "开始打包"

Write-Host "生成 versionfile.txt"
if (Test-Path -Path "create_versionfile.py") {
    python.exe create_versionfile.py
}

Write-Host "使用 Pyinstaller 进行打包"
pyinstaller.exe name_picker.spec --noconfirm

Write-Host "打包为 dist\name_picker.zip（最高 Deflate 压缩级别）"
Set-Location ./dist

if (Test-Path -Path "name_picker.zip") {
    Remove-Item -Path "name_picker.zip" -Force
}

tar.exe -cf "name_picker.zip" --format=zip --options zip:compression-level=9 "name_picker"

Pause
