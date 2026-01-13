import os
import sys
from cx_Freeze import setup, Executable

# ============================================================
# 版本資訊 - 請與 dictation-appV2.py 保持一致
# ============================================================
APP_VERSION = "2.1.0"
APP_NAME = "Aly&Adr默書輔助程式"
# ============================================================

sys.setrecursionlimit(2000)
# 獲取當前目錄
base_dir = os.path.abspath(os.path.dirname(__file__))

# 檢查 Tesseract 和 Poppler 目錄
tesseract_dir = r'C:\Program Files\Tesseract-OCR'
poppler_dir = r'C:\Program Files\poppler-24.08.0\Library\bin'

if not os.path.exists(tesseract_dir):
    print(f"警告: Tesseract 目錄不存在 {tesseract_dir}")
    sys.exit(1)

if not os.path.exists(poppler_dir):
    print(f"警告: Poppler 目錄不存在 {poppler_dir}")
    sys.exit(1)

# 構建包含檔案列表
include_files = [
    (tesseract_dir, "tesseract"),  # 包含整個 Tesseract 目錄
    (poppler_dir, "poppler"),      # 包含整個 Poppler 目錄
    ("Icon.ico", "Icon.ico")       # 圖標
]

# 構建選項
build_exe_options = {
    "packages": [
        "customtkinter",
        "pytesseract",
        "PIL",
        "pyttsx3",
        "gtts",
        "pygame",
        "cv2",
        "pdf2image",
        "requests",  # 確保這個已經在列表中
        "tempfile",
        "asyncio",
        "websockets",
        "uuid",
        "json",
        "os",
        "sys",
        "traceback",
        "win32com",
        "threading",
        "re",
        "multiprocessing",
        "urllib3",


    ],
    "includes": ["tkinter"],
    "include_files": include_files,
    "include_msvcr": True,     # 包含 Microsoft Visual C++ 運行庫
    "build_exe": "build/dictation_app", # 輸出目錄
    "optimize": 2,            # 優化級別
    "excludes": ["test", "unittest"],
}

# 創建可執行文件
executables = [
    Executable(
        "dictation-appV2.py",       # 主腳本文件
        base="Win32GUI",          # Windows GUI 應用
        icon="Icon.ico",          # 應用圖標
        shortcut_name=APP_NAME,
        shortcut_dir="DesktopFolder",
        target_name="DictationApp.exe", # 輸出可執行文件名
    )
]

# 運行設置
setup(
    name=APP_NAME,
    version=APP_VERSION,
    description=f"{APP_NAME} - 幫助Aly&Adr練習默書",
    options={"build_exe": build_exe_options},
    executables=executables
)