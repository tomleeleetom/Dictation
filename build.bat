@echo off
echo ==================================================
echo 構建 小朋友默書輔助程式 可執行文件
echo ==================================================

echo 清理先前的構建...
if exist "build" rd /s /q "build"
if exist "dist" rd /s /q "dist"
if exist "__pycache__" rd /s /q "__pycache__"

echo 使用 cx_Freeze 創建可執行文件...
python setup.py build

echo 創建發布文件夾...
mkdir dist

echo 複製文件到發布文件夾...
xcopy "build\dictation_app\*.*" "dist\" /E /I /H /Y

echo 創建環境變數更新批處理文件...
echo @echo off > "dist\更新環境變數.bat"
echo echo 添加 Tesseract 和 Poppler 到環境變數... >> "dist\更新環境變數.bat"
echo set TESSERACT_DIR=%%~dp0tesseract >> "dist\更新環境變數.bat"
echo setx PATH "%%TESSERACT_DIR%%;%%PATH%%" >> "dist\更新環境變數.bat"
echo set POPPLER_DIR=%%~dp0poppler >> "dist\更新環境變數.bat"
echo setx PATH "%%POPPLER_DIR%%;%%PATH%%" >> "dist\更新環境變數.bat"
echo echo 環境變數已更新，請重新啟動應用程式。 >> "dist\更新環境變數.bat"
echo pause >> "dist\更新環境變數.bat"

echo 檢查 Tesseract 和 Poppler 文件夾是否存在...
if not exist "dist\poppler" (
    echo 錯誤: 發布包中找不到 Poppler 文件夾!
    pause
    exit /b 1
)

if not exist "dist\tesseract" (
    echo 錯誤: 發布包中找不到 Tesseract 文件夾!
    pause
    exit /b 1
)

echo 創建使用說明...
echo 小朋友默書輔助程式使用說明 > "dist\使用說明.txt"
echo ================================== >> "dist\使用說明.txt"
echo 1. 第一次使用時，請先執行「更新環境變數.bat」 >> "dist\使用說明.txt"
echo 2. 雙擊「DictationApp.exe」執行程式 >> "dist\使用說明.txt"
echo 3. 如遇到任何問題，請確保 tesseract 和 poppler 文件夾與程式在同一目錄下 >> "dist\使用說明.txt"
echo 4. 程式第一次運行可能會較慢，請耐心等待 >> "dist\使用說明.txt"

echo 創建 ZIP 文檔...
powershell Compress-Archive -Path "dist\*" -DestinationPath "小朋友默書輔助程式.zip" -Force

echo ==================================================
echo 構建完成！
echo 可執行文件包位於「dist」文件夾。
echo 已創建 ZIP 文檔:「小朋友默書輔助程式.zip」
echo ==================================================
pause