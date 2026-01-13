import os
import sys
import logging

# ============================================================
# 版本資訊 - 修改後請更新這裡（同時更新 setup.py）
# ============================================================
APP_VERSION = "2.1.0"
APP_NAME = "Aly&Adr默書輔助程式"
# ============================================================

# 【新增】隱藏 comtypes 的 INFO 訊息（紅色但非錯誤）
logging.getLogger('comtypes').setLevel(logging.WARNING)

import customtkinter as ctk
from tkinter import filedialog, messagebox
import pytesseract
from PIL import Image, ImageTk
import pyttsx3
import threading
import time
from gtts import gTTS
import cv2
import pygame
import asyncio
import json
import uuid
import websockets
import traceback
import tkinter as tk
import tempfile
import requests
import re


# Update the resource_path function
def resource_path(relative_path):
    """獲取資源的絕對路徑"""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")

    return os.path.join(base_path, relative_path)


def get_app_directory():
    """獲取應用程序運行目錄，兼容打包和非打包環境"""
    try:
        # PyInstaller 創建的臨時文件夾
        base_dir = sys._MEIPASS
    except Exception:
        # 正常運行時的目錄
        base_dir = os.path.dirname(os.path.abspath(__file__))

    return base_dir


def get_temp_directory(folder_name):
    """獲取可寫入的臨時目錄，確保其存在"""
    # 使用純英文名稱，避免特殊字符
    temp_dir = os.path.join(tempfile.gettempdir(), "DictationHelper", folder_name)

    # 確保目錄存在
    os.makedirs(temp_dir, exist_ok=True)

    print(f"使用臨時目錄: {temp_dir}")
    return temp_dir


class EdgeTTS:
    """使用Microsoft Edge TTS服務進行文字轉語音"""

    def __init__(self):
        self.voices = {}
        self.load_voices()

    def load_voices(self):
        try:
            # 獲取可用的語音列表
            response = requests.get(
                "https://speech.platform.bing.com/consumer/speech/synthesize/readaloud/voices/list?trustedclienttoken=6A5AA1D4EAFF4E9FB37E23D68491D6F4")
            voices = response.json()

            # 存儲語音信息
            for voice in voices:
                locale = voice.get("Locale", "")
                name = voice.get("ShortName", "")
                gender = voice.get("Gender", "")

                if locale not in self.voices:
                    self.voices[locale] = []

                self.voices[locale].append({
                    "name": name,
                    "gender": gender
                })

            print(f"成功加載 {len(voices)} 個語音")
        except Exception as e:
            print(f"加載語音失敗: {str(e)}")
            # 提供一些默認的廣東話語音選項
            self.voices = {
                "zh-HK": [
                    {"name": "zh-HK-HiuGaaiNeural", "gender": "Female"},
                    {"name": "zh-HK-HiuMaanNeural", "gender": "Female"},
                    {"name": "zh-HK-WanLungNeural", "gender": "Male"}
                ]
            }

    async def generate_speech(self, text, voice_name, output_file):
        """使用Edge TTS生成語音"""
        websocket = None
        try:
            # 生成唯一的請求ID
            request_id = str(uuid.uuid4())

            # 連接WebSocket
            url = f"wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1?TrustedClientToken=6A5AA1D4EAFF4E9FB37E23D68491D6F4"

            print(f"正在連接到Edge TTS服務...")
            websocket = await websockets.connect(url)

            # 發送配置信息 - 按照Edge TTS協議格式發送
            config_message = json.dumps({
                "context": {
                    "synthesis": {
                        "audio": {
                            "metadataOptions": {
                                "sentenceBoundaryEnabled": "false",
                                "wordBoundaryEnabled": "false"
                            },
                            "outputFormat": "audio-24khz-48kbitrate-mono-mp3"
                        }
                    }
                }
            })
            await websocket.send(f"Content-Type:application/json\r\n\r\n{config_message}")
            print("已發送配置信息")

            # 發送SSML請求
            ssml = f"""<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xmlns:mstts="https://www.w3.org/2001/mstts" xml:lang="zh-HK">
    <voice name="{voice_name}">
    <prosody rate="0%" pitch="0%">
    {text}
    </prosody>
    </voice>
    </speak>"""

            message = json.dumps({
                "ssml": ssml,
                "requestId": request_id,
                "onlineSpeechSkus": ["hk-HongKong"]
            })
            await websocket.send(
                f"Path:speech.config\r\nX-RequestId:{request_id}\r\nContent-Type:application/json\r\n\r\n{message}")
            print(f"已發送語音合成請求: {voice_name}")

            # 接收音頻數據
            audio_data = bytearray()
            end_received = False

            try:
                # 設置接收超時
                max_retries = 15  # 最大重試次數
                retry_count = 0

                while not end_received and retry_count < max_retries:
                    try:
                        response = await asyncio.wait_for(websocket.recv(), timeout=3)

                        if isinstance(response, str):
                            if "Path:turn.start" in response:
                                print(f"開始接收音頻...")
                            elif "Path:turn.end" in response:
                                print(f"音頻接收完成")
                                end_received = True
                            elif "Path:audio" in response:  # 有時候會收到這種控制消息
                                pass  # 忽略音頻控制信息
                            else:
                                print(f"收到未知控制消息: {response[:50]}...")
                        else:
                            # 收集二進制音頻數據
                            audio_data.extend(response)
                            # 如果已經收到了部分音頻數據，減少超時時間
                            if len(audio_data) > 0:
                                retry_count = 0  # 重置重試計數
                    except asyncio.TimeoutError:
                        retry_count += 1
                        print(f"接收超時 ({retry_count}/{max_retries})，重試中...")
                        # 如果已經收到了一些數據，可以考慮提前結束
                        if len(audio_data) > 10000:  # 如果已經收到了足夠多的音頻數據
                            print("已收到足夠的音頻數據，停止接收")
                            break

                # 將收集的所有音頻數據寫入文件
                if audio_data:
                    with open(output_file, "wb") as f:
                        f.write(audio_data)

                    # 驗證文件是否創建成功
                    if os.path.exists(output_file):
                        file_size = os.path.getsize(output_file)
                        print(f"語音已生成並保存到 {output_file} (大小: {file_size} 字節)")
                        return file_size > 0  # 返回成功，前提是文件大小大於0
                    else:
                        print(f"文件未成功創建: {output_file}")
                        return False
                else:
                    print("未收到任何音頻數據")
                    return False

            finally:
                # 對於網絡連接問題的優雅處理
                try:
                    # 不使用 closed 屬性，直接嘗試關閉
                    await websocket.close()
                    print("WebSocket連接已主動關閉")
                except Exception as e:
                    print(f"關閉WebSocket時出錯 (這是預期內的): {str(e)}")

        except Exception as e:
            print(f"生成語音時出錯: {str(e)}")
            if websocket:
                try:
                    await websocket.close()
                except Exception as close_error:
                    print(f"錯誤後關閉WebSocket失敗 (忽略): {str(close_error)}")
            return False

    def get_voice_for_locale(self, locale, gender="Female"):
        """獲取指定語言和性別的語音"""
        if locale in self.voices:
            for voice in self.voices[locale]:
                if voice["gender"] == gender:
                    return voice["name"]

            # 如果沒有找到指定性別的語音，返回第一個
            if self.voices[locale]:
                return self.voices[locale][0]["name"]

        # 默認返回女性廣東話語音
        return "zh-HK-HiuGaaiNeural"


class DictationApp:
    def __init__(self, root):
        self.root = root
        # 【修改】標題顯示版本號
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry("1400x800")

        # 設定最小視窗大小
        self.root.minsize(1000, 700)

        # 獲取應用程序運行的目錄
        self.app_dir = get_app_directory()
        print(f"應用程序目錄: {self.app_dir}")

        # 創建臨時目錄
        self.temp_audio_dir = get_temp_directory("temp_speech")
        self.temp_images_dir = get_temp_directory("temp_images")

        # 初始化語言變量
        self.language_var = ctk.StringVar(value="zh-HK")  # 預設為廣東話

        # 為每種語言添加語音選擇變數
        self.mandarin_voice_var = ctk.StringVar()
        self.cantonese_voice_var = ctk.StringVar()
        self.english_voice_var = ctk.StringVar()

        # 添加重複播放相關變數
        self.repeat_count_var = ctk.IntVar(value=1)  # 預設播放2次
        self.repeat_delay_var = ctk.IntVar(value=1)  # 預設重複間隔1秒

        # 添加字數分割相關變數
        # 【修復】改用 StringVar 避免空字串導致的錯誤
        self.char_count_var = ctk.StringVar(value="6")  # 預設6個字一分割

        # 【新增】按鍵設定變量（默認值）
        self.key_bindings = {
            "play_next": "space",  # 播放下一句
            "replay_current": "End",  # 重播當前句
            "replay_previous": "BackSpace",  # 重播上一句
            "restart": "Home"  # 重新開始
        }
        # 載入已保存的按鍵設定
        self.load_key_bindings()

        if getattr(sys, 'frozen', False):  # 判斷是否是打包後的環境
            # 使用打包後的環境路徑
            self.tesseract_path = os.path.join(os.path.dirname(sys.executable), "tesseract", "tesseract.exe")
            # 使用打包後的 Poppler 路徑
            self.poppler_path = os.path.join(os.path.dirname(sys.executable), "poppler")

            # 確保路徑正確
            print(f"打包環境下的 Tesseract 路徑: {self.tesseract_path}")
            print(f"打包環境下的 Poppler 路徑: {self.poppler_path}")

            # 添加到環境變量
            os.environ["PATH"] = os.path.join(os.path.dirname(sys.executable), "tesseract") + os.pathsep + os.environ[
                "PATH"]
            os.environ["PATH"] = self.poppler_path + os.pathsep + os.environ["PATH"]
            print(f"已將 Tesseract 和 Poppler 路徑添加到環境變量")
        else:
            # 開發環境使用原路徑
            self.tesseract_path = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
            self.poppler_path = r'C:\Program Files\poppler-24.08.0\Library\bin'

            # 確保 Tesseract 在環境變量中
            tesseract_dir = os.path.dirname(self.tesseract_path)
            if tesseract_dir not in os.environ["PATH"]:
                os.environ["PATH"] = tesseract_dir + os.pathsep + os.environ["PATH"]
                print(f"已將 Tesseract 路徑添加到環境變量: {tesseract_dir}")

            # 確保 Poppler 在環境變量中
            if self.poppler_path not in os.environ["PATH"]:
                os.environ["PATH"] = self.poppler_path + os.pathsep + os.environ["PATH"]
                print(f"已將 Poppler 路徑添加到環境變量: {self.poppler_path}")

        # 設置 pytesseract 路徑
        pytesseract.pytesseract.tesseract_cmd = self.tesseract_path

        # 初始化語音類別字典
        self.all_voices = {}
        self.voice_categories = {
            "zh-CN": [],  # 普通話
            "zh-HK": [],  # 廣東話
            "en": []  # 英文
        }

        # 分類所有可用的語音 - 必須在 setup_ui 之前完成
        self.categorize_available_voices()

        # 設置基本佈局
        self.setup_ui()

        # 初始化 Edge TTS 引擎
        self.edge_tts = EdgeTTS()

        # 初始化 pygame 音頻系統 (用於播放 MP3)
        pygame.mixer.init()

        # 圖片和文本數據
        self.image_path = None
        self.image = None
        self.text_content = ""
        self.is_speaking = False
        self.speech_thread = None

        # 修改為：
        self.app_dir = get_app_directory()
        self.temp_audio_dir = get_temp_directory("temp_speech")
        self.temp_images_dir = get_temp_directory("temp_images")

        self.rename_gtts_options()

        # 確保臨時目錄存在
        for dir_path in [self.temp_audio_dir, self.temp_images_dir]:
            if not os.path.exists(dir_path):
                try:
                    os.makedirs(dir_path)
                    print(f"已創建目錄: {dir_path}")
                except Exception as e:
                    print(f"創建目錄失敗 {dir_path}: {str(e)}")

        # 載入必要的資訊
        print("支持的 Edge TTS 語音:")
        for locale, voices in self.edge_tts.voices.items():
            for voice in voices:
                print(f"{locale} - {voice['name']} ({voice['gender']})")

        # 打印支持的 gTTS 語言
        try:
            from gtts.lang import tts_langs
            self.available_langs = tts_langs()
            print("\n支持的 gTTS 語言:")
            for code, lang in self.available_langs.items():
                print(f"{code}: {lang}")
        except Exception as e:
            print(f"無法獲取 gTTS 支持的語言列表: {str(e)}")

        # 在程式啟動時執行這段代碼
        found_gtts_en = False
        for voice in self.voice_categories["en"]:
            if voice["id"] == "gtts_en":
                found_gtts_en = True
                break

        if not found_gtts_en:
            self.voice_categories["en"].append({
                "id": "gtts_en",
                "name": "gTTS Online (英文)",
                "display_name": "TTS Anna (英文)",
                "is_online": True
            })
            print("手動添加 gTTS 英文選項")

        # 確保重命名操作在所有選項都添加完成後執行
        self.rename_gtts_options()

        # 添加執行緒鎖和狀態追蹤
        self.speech_lock = threading.Lock()
        self.active_threads = []

    def categorize_available_voices(self):
        """分類所有可用語音 - 【修復版】更穩健的語音匹配"""
        # 初始化語音類別
        self.voice_categories = {
            "zh-CN": [],  # 普通話
            "zh-HK": [],  # 廣東話
            "en": []  # 英文
        }

        # 初始化全部語音列表
        self.all_voices = {}

        # 【修復】不要每次都創建新引擎，檢查是否已存在
        if not hasattr(self, 'engine') or self.engine is None:
            self.engine = pyttsx3.init()

        # 針對你系統中的具體語音設定顯示名稱
        custom_display_names = {
            "Microsoft David Desktop - English (United States)": "Tom",
            "Microsoft Zira Desktop - English (United States)": "Adrina",
            "Microsoft Tracy Desktop - Chinese(Traditional, HongKong SAR)": "Tammy",
            "Microsoft Huihui Desktop - Chinese (Simplified)": "華華老師"
        }

        try:
            # 獲取所有可用的語音
            voices = self.engine.getProperty('voices')
            print(f"發現 {len(voices)} 個系統語音")

            # 遍歷所有語音
            for voice in voices:
                voice_id = voice.id
                voice_name = voice.name

                # 將語音添加到全部列表
                self.all_voices[voice_id] = {
                    "name": voice_name,
                    "id": voice_id
                }

                # 記錄所有語音
                print(f"檢查語音: {voice_name} (ID: {voice_id})")

                # 【修復】使用更寬鬆的匹配邏輯
                voice_lower = voice_name.lower()

                # 華華老師 (普通話) - 多種匹配方式
                if ("huihui" in voice_lower or
                        "chinese (simplified)" in voice_lower or
                        "chinese simplified" in voice_lower or
                        voice_name == "Microsoft Huihui Desktop - Chinese (Simplified)"):
                    display_name = "華華老師"
                    self.voice_categories["zh-CN"].append({
                        "id": voice_id,
                        "name": voice_name,
                        "display_name": f"{display_name} (普通話)"
                    })
                    print(f"識別為普通話語音: {display_name}")

                # Tammy (廣東話) - 多種匹配方式
                elif ("tracy" in voice_lower or
                      "hongkong" in voice_lower or
                      "hong kong" in voice_lower or
                      "traditional" in voice_lower or
                      voice_name == "Microsoft Tracy Desktop - Chinese(Traditional, HongKong SAR)"):
                    display_name = "Tammy"
                    self.voice_categories["zh-HK"].append({
                        "id": voice_id,
                        "name": voice_name,
                        "display_name": f"{display_name} (廣東話)"
                    })
                    print(f"識別為廣東話語音: {display_name}")

                # Tom (英文) - David 語音
                elif ("david" in voice_lower or
                      voice_name == "Microsoft David Desktop - English (United States)"):
                    display_name = "Tom"
                    self.voice_categories["en"].append({
                        "id": voice_id,
                        "name": voice_name,
                        "display_name": f"{display_name} (英文)"
                    })
                    print(f"識別為英文語音: {display_name}")

                # Adrina (英文) - Zira 語音
                elif ("zira" in voice_lower or
                      voice_name == "Microsoft Zira Desktop - English (United States)"):
                    display_name = "Adrina"
                    self.voice_categories["en"].append({
                        "id": voice_id,
                        "name": voice_name,
                        "display_name": f"{display_name} (英文)"
                    })
                    print(f"識別為英文語音: {display_name}")

                # 其他英文語音
                elif "english" in voice_lower:
                    display_name = custom_display_names.get(voice_name, voice_name)
                    self.voice_categories["en"].append({
                        "id": voice_id,
                        "name": voice_name,
                        "display_name": f"{display_name} (英文)"
                    })
                    print(f"識別為英文語音: {display_name}")

            # 添加 gTTS 在線選項（作為備用）
            self.add_gtts_fallback_options()

            # 【修復】只在語音變數為空時才設置默認值，不要覆蓋用戶選擇
            for lang, voices in self.voice_categories.items():
                if voices:
                    if lang == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                        # 只在變數為空時才設置默認值
                        if not self.mandarin_voice_var.get():
                            self.mandarin_voice_var.set(voices[0]["id"] if voices else "")
                    elif lang == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                        if not self.cantonese_voice_var.get():
                            self.cantonese_voice_var.set(voices[0]["id"] if voices else "")
                    elif lang == "en" and hasattr(self, 'english_voice_var'):
                        if not self.english_voice_var.get():
                            self.english_voice_var.set(voices[0]["id"] if voices else "")

            # 【新增】打印最終的語音列表
            print("=== 最終語音列表 ===")
            for lang, voices in self.voice_categories.items():
                print(f"{lang}: {[v.get('display_name', v.get('name')) for v in voices]}")

        except Exception as e:
            print(f"分類語音時出錯: {str(e)}")
            traceback.print_exc()

    def add_gtts_fallback_options(self):
        """添加gTTS在線語音作為備用選項"""
        try:
            # 檢查中文選項
            zh_cn_xiaoli_exists = False
            for voice in self.voice_categories["zh-CN"]:
                if voice["id"] == "gtts_zh_cn_xiaoli":
                    zh_cn_xiaoli_exists = True
                    break

            if not zh_cn_xiaoli_exists:
                self.voice_categories["zh-CN"].append({
                    "id": "gtts_zh_cn_xiaoli",
                    "name": "gTTS Online (普通話-小麗)",
                    "display_name": "李老師 (普通話)",  # 新的普通話語音選項
                    "is_online": True
                })
                print("添加 gTTS 第二個普通話選項 (小麗)")

            # 檢查廣東話選項
            zh_hk_exists = False
            for voice in self.voice_categories["zh-HK"]:
                if voice["id"] == "gtts_zh_hk":
                    zh_hk_exists = True
                    break

            if not zh_hk_exists:
                self.voice_categories["zh-HK"].append({
                    "id": "gtts_zh_hk",
                    "name": "gTTS Online (廣東話)",
                    "display_name": "Lily (廣東話)",
                    "is_online": True
                })
                print("添加 gTTS 廣東話備用選項")

            # 關鍵修改：檢查英文 gTTS 選項
            en_gtts_exists = False
            for voice in self.voice_categories["en"]:
                if voice["id"] == "gtts_en":
                    en_gtts_exists = True
                    break

            if not en_gtts_exists:
                self.voice_categories["en"].append({
                    "id": "gtts_en",
                    "name": "gTTS Online (英文)",
                    "display_name": "Alyssa (英文)",  # 直接設定正確的顯示名稱
                    "is_online": True
                })
                print("添加 gTTS 英文選項")

        except Exception as e:
            print(f"添加gTTS備用選項時出錯: {str(e)}")

    def update_voice_dropdown(self):
        """根據當前選擇的語言更新語音下拉菜單 - 徹底使用顯示名稱版"""
        language = self.language_var.get()
        print(f"更新語音下拉選單，當前語言: {language}")

        # 獲取當前語言的語音列表
        voices = self.voice_categories.get(language, [])

        # 打印所有可用的語音選項
        print(f"當前語言下可用的語音選項:")
        for i, v in enumerate(voices):
            print(f"  {i + 1}. ID: {v['id']}, 顯示名稱: {v.get('display_name', v.get('name', '未命名'))}")

        # 創建完全獨立的顯示名稱列表
        display_names = []
        id_to_display = {}  # ID到顯示名稱的映射

        for voice in voices:
            # 使用 display_name，如果沒有就用 name
            display_name = voice.get("display_name", voice.get("name", "未命名語音"))
            display_names.append(display_name)
            id_to_display[voice["id"]] = display_name

        # 如果沒有語音選項
        if not display_names:
            display_names = ["無可用語音"]
            print("警告: 當前語言下沒有可用語音")

        # 設置下拉選單選項
        if hasattr(self, 'voice_dropdown') and self.voice_dropdown:
            self.voice_dropdown.configure(values=display_names)

        # 根據當前選中的語音ID設置選中項
        current_voice_var = None
        if language == "zh-CN":
            current_voice_var = self.mandarin_voice_var
        elif language == "zh-HK":
            current_voice_var = self.cantonese_voice_var
        elif language == "en":
            current_voice_var = self.english_voice_var

        if current_voice_var and current_voice_var.get():
            voice_id = current_voice_var.get()
            print(f"當前選中的語音ID: {voice_id}")

            if voice_id in id_to_display:
                selected_display = id_to_display[voice_id]
                print(f"對應的顯示名稱: {selected_display}")

                if hasattr(self, 'voice_dropdown') and self.voice_dropdown:
                    self.voice_dropdown.set(selected_display)
            else:
                print(f"警告: 找不到語音ID {voice_id} 對應的顯示名稱")
                # 如果找不到對應ID，則選擇第一個
                if display_names and display_names[0] != "無可用語音":
                    if hasattr(self, 'voice_dropdown') and self.voice_dropdown:
                        self.voice_dropdown.set(display_names[0])
                    print(f"已選擇第一個可用語音: {display_names[0]}")
        else:
            print("沒有選中的語音ID")
            # 默認選擇第一個
            if display_names and display_names[0] != "無可用語音":
                if hasattr(self, 'voice_dropdown') and self.voice_dropdown:
                    self.voice_dropdown.set(display_names[0])
                print(f"已選擇第一個可用語音: {display_names[0]}")

    # 首先，在程式初始化完成後，直接修改已有的 gTTS 選項
    def rename_gtts_options(self):
        """直接重命名 gTTS 語音選項"""
        # 確保有英文 gTTS 選項
        found_english = False
        for voice in self.voice_categories["en"]:
            if voice["id"] == "gtts_en":
                voice["display_name"] = "Alyssa (英文)"
                print(f"已重命名英文選項為: {voice['display_name']}")
                found_english = True
                break

        # 如果沒有找到，添加它
        if not found_english:
            self.voice_categories["en"].append({
                "id": "gtts_en",
                "name": "gTTS Online (英文)",
                "display_name": "Alyssa (英文)",
                "is_online": True
            })
            print("手動添加並重命名 gTTS 英文選項")

        # 重命名廣東話選項
        for voice in self.voice_categories["zh-HK"]:
            if voice["id"] == "gtts_zh_hk":
                voice["display_name"] = "Lily (廣東話)"
                print(f"已重命名廣東話選項為: {voice['display_name']}")
                break

        # 更新下拉選單
        if hasattr(self, 'update_voice_dropdown'):
            self.update_voice_dropdown()

    def on_voice_selected(self, choice):
        """處理用戶選擇語音的事件 - 修正版"""
        try:
            language = self.language_var.get()

            # 找到選擇的語音在列表中的位置
            selected_voice_name = self.voice_dropdown.get()
            selected_voice = None

            # 注意：這裡要比較 display_name 而不是 name
            for voice in self.voice_categories[language]:
                if voice["display_name"] == selected_voice_name:
                    selected_voice = voice
                    break

            if not selected_voice:
                print(f"找不到與'{selected_voice_name}'匹配的語音")
                return

            selected_voice_id = selected_voice["id"]
            voice_name = selected_voice["name"]

            # 更新相應的語音變數
            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                self.mandarin_voice_var.set(selected_voice_id)
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                self.cantonese_voice_var.set(selected_voice_id)
            elif language == "en" and hasattr(self, 'english_voice_var'):
                self.english_voice_var.set(selected_voice_id)

            print(f"已選擇語音: {voice_name} (ID: {selected_voice_id}, 顯示名稱: {selected_voice_name})")

            # 特殊處理Tracy語音
            if "tracy" in voice_name.lower() and language != "zh-HK":
                messagebox.showwarning("語音不匹配",
                                       "注意: Tammy語音只適合廣東話，在其他語言模式下可能無法正常工作")

            if selected_voice_id and selected_voice_id.startswith("gtts_"):
                # 禁用或淡化語速滑塊
                self.speed_scale.configure(state="disabled")
                # 顯示提示
                messagebox.showinfo("語速限制", "此語音不支持調整語速。如需調整語速，請選擇其他語音。")
            else:
                # 啟用語速滑塊
                self.speed_scale.configure(state="normal")

        except Exception as e:
            print(f"選擇語音時出錯: {str(e)}")
            traceback.print_exc()

    def add_sentence_numbers(self):
        """為文字框內容添加句子編號"""
        try:
            # 獲取當前文本內容
            current_text = self.text_box.get("0.0", "end").strip()
            if not current_text:
                return  # 如果沒有內容則不執行

            # 先禁用文本框，避免閃爍
            self.text_box.configure(state="disabled")

            # 拆分文本為句子
            sentences = self.split_into_sentences(current_text)
            if not sentences:
                self.text_box.configure(state="normal")
                return

            # 清空文本框
            self.text_box.configure(state="normal")
            self.text_box.delete("0.0", "end")

            # 添加帶編號的句子
            numbered_text = ""
            for i, sentence in enumerate(sentences):
                numbered_text += f"[{i + 1}] {sentence}\n\n"

            # 將帶編號的文本插入到文本框
            self.text_box.delete("0.0", "end")
            self.text_box.insert("0.0", numbered_text)

            # 更新當前文本內容，但不包含編號
            self.text_content = current_text

            # 重新啟用文本框
            self.text_box.configure(state="normal")

            print(f"已為文本添加句子編號，共 {len(sentences)} 句")
        except Exception as e:
            print(f"添加句子編號時出錯: {str(e)}")
            traceback.print_exc()
            # 出錯時恢復文本框狀態
            self.text_box.configure(state="normal")

    def remove_sentence_numbers(self):
        """從文字框中移除句子編號"""
        try:
            # 獲取當前帶編號的文本
            numbered_text = self.text_box.get("0.0", "end").strip()
            if not numbered_text:
                return

            # 如果存在原始文本，直接使用
            if hasattr(self, 'text_content') and self.text_content:
                self.text_box.delete("0.0", "end")
                self.text_box.insert("0.0", self.text_content)
                return

            # 否則嘗試移除編號
            import re
            # 正則表達式匹配 [數字] 格式
            clean_text = re.sub(r'\[\d+\]\s*', '', numbered_text)

            self.text_box.delete("0.0", "end")
            self.text_box.insert("0.0", clean_text)

            print("已移除句子編號")
        except Exception as e:
            print(f"移除句子編號時出錯: {str(e)}")
            traceback.print_exc()

    def update_font_size(self, value):
        """更新文字框字體大小"""
        size = int(value)
        self.font_size_display.configure(text=str(size))
        self.text_box.configure(font=("Arial", size))

    def launch_windows_scan(self):
        """直接啟動Windows掃描應用程式"""
        try:
            import subprocess
            import time

            # 創建自定義置頂訊息框
            scan_info = ctk.CTkToplevel(self.root)
            scan_info.title("掃描提示")
            scan_info.geometry("400x200")
            scan_info.resizable(False, False)

            # 設為模態對話框並置頂
            scan_info.transient(self.root)
            scan_info.grab_set()
            scan_info.attributes('-topmost', True)

            # 計算對話框置中位置
            window_x = self.root.winfo_rootx() + (self.root.winfo_width() // 2) - 200
            window_y = self.root.winfo_rooty() + (self.root.winfo_height() // 2) - 100
            scan_info.geometry(f"+{window_x}+{window_y}")

            # 創建對話框內容
            frame = ctk.CTkFrame(scan_info)
            frame.pack(fill="both", expand=True, padx=20, pady=20)

            # 提示訊息
            message_label = ctk.CTkLabel(
                frame,
                text="Windows掃描程式已啟動。\n完成掃描後，請儲存文件，然後使用「載入圖片」按鈕載入掃描結果。",
                font=("Arial", 14),
                wraplength=360
            )
            message_label.pack(pady=20)

            # 確認按鈕 - 關閉對話框後啟動掃描應用
            def on_ok_clicked():
                scan_info.destroy()

                # 稍微延遲後啟動掃描應用，以確保訊息框已完全關閉
                time.sleep(0.5)
                try:
                    # 使用r前綴確保路徑正確解析
                    subprocess.Popen(r'explorer.exe shell:appsFolder\Microsoft.WindowsScan_8wekyb3d8bbwe!App')
                except Exception as launch_e:
                    print(f"啟動掃描程式失敗: {str(launch_e)}")
                    try:
                        subprocess.Popen("wfs.exe")
                    except Exception as wfs_e:
                        print(f"啟動Windows傳真與掃描失敗: {str(wfs_e)}")
                        messagebox.showinfo("掃描提示",
                                            "無法自動啟動掃描程式。\n請手動開啟掃描應用程式，完成掃描後再使用「載入圖片」按鈕。")

            # 確認按鈕
            ok_button = ctk.CTkButton(
                frame,
                text="確定",
                command=on_ok_clicked,
                width=100
            )
            ok_button.pack(pady=10)

            # 添加 Enter 鍵綁定
            scan_info.bind("<Return>", lambda event: on_ok_clicked())

            # 強制獲取焦點
            scan_info.focus_force()

        except Exception as e:
            messagebox.showerror("錯誤", f"無法創建掃描提示: {str(e)}")
            print(f"創建掃描提示時出錯: {str(e)}")

    def setup_ui(self):
        # 創建主要容器
        self.main_container = ctk.CTkFrame(self.root)
        self.main_container.pack(fill="both", expand=True, padx=10, pady=10)

        # 頂部按鈕區域
        self.top_frame = ctk.CTkFrame(self.main_container)
        self.top_frame.pack(fill="x", padx=5, pady=5)

        self.btn_load_pdf = ctk.CTkButton(
            self.top_frame,
            text="載入 PDF",
            command=self.load_pdf_for_ocr,
            width=120,
            fg_color="#4a6cd1"
        )
        self.btn_load_pdf.pack(side="left", padx=5, pady=5)

        # 頂部按鈕 - 左側
        self.btn_take_photo = ctk.CTkButton(
            self.top_frame,
            text="拍照",
            command=self.take_photo,
            width=120,
            fg_color="#4a6cd1"
        )
        self.btn_take_photo.pack(side="left", padx=5, pady=5)

        # 頂部按鈕 - 左側 (添加掃描按鈕)
        self.btn_scanner = ctk.CTkButton(
            self.top_frame,
            text="印表機掃描",
            command=self.launch_windows_scan,
            width=120,
            fg_color="#4a6cd1"
        )
        self.btn_scanner.pack(side="left", padx=5, pady=5)

        self.btn_load_image = ctk.CTkButton(
            self.top_frame,
            text="載入圖片",
            command=self.load_image,
            width=120,
            fg_color="#4a6cd1"
        )
        self.btn_load_image.pack(side="left", padx=5, pady=5)

        self.btn_ocr = ctk.CTkButton(
            self.top_frame,
            text="識別文字",
            command=self.perform_ocr,
            width=120,
            fg_color="#8E44AD"
        )
        self.btn_ocr.pack(side="left", padx=5, pady=5)

        # 頂部按鈕 - 右側 (儲存和載入文字按鈕)
        self.btn_save_text = ctk.CTkButton(
            self.top_frame,
            text="儲存文字",
            command=self.save_text,
            width=120,
            fg_color="#FF9500",  # 橙色
            hover_color="#E67E00"
        )
        self.btn_save_text.pack(side="right", padx=5, pady=5)

        self.btn_load_text = ctk.CTkButton(
            self.top_frame,
            text="載入文字",
            command=self.load_text,
            width=120,
            fg_color="#00A86B",  # 綠色
            hover_color="#008C58"
        )
        self.btn_load_text.pack(side="right", padx=5, pady=5)

        # 中間區域 (左右分割)
        self.middle_frame = ctk.CTkFrame(self.main_container)
        self.middle_frame.pack(fill="both", expand=True, padx=5, pady=5)

        # 左側 - 圖片預覽
        self.left_frame = ctk.CTkFrame(self.middle_frame)
        self.left_frame.pack(side="left", fill="both", expand=True, padx=5, pady=5)

        # 圖片預覽標籤
        self.image_label = ctk.CTkLabel(
            self.left_frame,
            text="圖片預覽",
            fg_color=("#F3F3F3", "#333333"),
            corner_radius=8
        )
        self.image_label.pack(fill="both", expand=True, padx=10, pady=10)

        # 右側 - 文字和控制
        self.right_frame = ctk.CTkFrame(self.middle_frame)
        self.right_frame.pack(side="right", fill="both", expand=True, padx=5, pady=5)

        # 文字區域標籤和字體大小控制框架
        text_label_frame = ctk.CTkFrame(self.right_frame, fg_color="transparent")
        text_label_frame.pack(fill="x", padx=10, pady=(10, 5))

        # 文字區域標籤 - 靠左
        text_label_container = ctk.CTkFrame(text_label_frame, fg_color="transparent")
        text_label_container.pack(side="left", fill="x", expand=True)

        text_label = ctk.CTkLabel(text_label_container, text="識別到的文字:", anchor="w")
        text_label.pack(side="left", padx=(0, 10))

        # 字體大小控制 - 置中的容器
        font_size_container = ctk.CTkFrame(text_label_frame, fg_color="transparent")
        font_size_container.pack(side="left", fill="x", expand=True)

        # 字體大小內部容器，用於實現置中
        font_size_inner = ctk.CTkFrame(font_size_container, fg_color="transparent")
        font_size_inner.pack(anchor="center")

        # 字體大小標籤
        font_size_label = ctk.CTkLabel(font_size_inner, text="字體大小:", anchor="w")
        font_size_label.pack(side="left", padx=(0, 5))

        # 創建字體大小變數
        self.font_size_var = ctk.IntVar(value=18)  # 預設14號字

        # 創建滑桿
        font_size_slider = ctk.CTkSlider(
            font_size_inner,
            from_=8,
            to=68,
            number_of_steps=18,
            variable=self.font_size_var,
            command=self.update_font_size,
            width=150
        )
        font_size_slider.pack(side="left", padx=5)

        # 顯示當前字體大小的標籤
        self.font_size_display = ctk.CTkLabel(font_size_inner, text="18", width=30)
        self.font_size_display.pack(side="left", padx=5)

        # 顯示句子編號按鈕 - 靠右
        button_container = ctk.CTkFrame(text_label_frame, fg_color="transparent")
        button_container.pack(side="right", fill="x", expand=True)

        self.toggle_numbers_btn = ctk.CTkButton(
            button_container,
            text="顯示句子編號",
            command=self.toggle_sentence_numbers,
            width=120,
            fg_color="#008000",
            hover_color="#E67E00"
        )
        self.toggle_numbers_btn.pack(side="right", padx=10)

        # 文字框
        # 在創建文字框時確保這些設置
        self.text_box = ctk.CTkTextbox(
            self.right_frame,
            height=200,
            wrap="word",  # 這確保按詞換行而不是按字元
            fg_color=("#FFFFFF", "#2B2B2B"),
            text_color=("#000000", "#FFFFFF"),
            border_width=1,
            border_color=("#CCCCCC", "#555555"),
            corner_radius=8,
            font=("Arial", 16)
        )
        self.text_box.pack(fill="both", expand=True, padx=10, pady=5)

        # 添加右鍵選單功能
        self.add_text_context_menu()

        # Windows語音輸入提示
        voice_input_tip = ctk.CTkLabel(
            self.right_frame,
            text="提示: 按Win+H可使用Windows語音輸入",
            text_color=("#3B88C3", "#6BA9E6"),
            font=("Arial", 15)
        )
        voice_input_tip.pack(anchor="e", padx=10, pady=2)

        # 朗讀控制按鈕 - 直接放在文字框下方
        reading_control_frame = ctk.CTkFrame(self.right_frame)
        reading_control_frame.pack(fill="x", padx=10, pady=5)

        # 朗讀控制標題
        reading_title = ctk.CTkLabel(
            reading_control_frame,
            text="朗讀控制",
            font=("Arial", 14, "bold")
        )
        reading_title.pack(anchor="center", padx=5, pady=2)  # 標題也置中

        # 將按鈕放在中央對齊的框架中
        buttons_frame = ctk.CTkFrame(reading_control_frame, fg_color="transparent")
        buttons_frame.pack(pady=2)  # 不使用 fill="x"，並且不設置side

        # 創建一個容器來實現置中
        center_container = ctk.CTkFrame(buttons_frame, fg_color="transparent")
        center_container.pack(pady=5)  # 使用默認的center對齊

        self.btn_play = ctk.CTkButton(
            center_container,
            text="開始朗讀",
            command=self.start_speaking,
            width=100,
            height=32,
            fg_color="#4CAF50",
            hover_color="#3d8b40"
        )
        self.btn_play.pack(side="left", padx=5)

        self.btn_stop = ctk.CTkButton(
            center_container,
            text="停止朗讀",
            command=self.stop_speaking,
            width=100,
            height=32,
            fg_color="#F44336",
            hover_color="#D32F2F"
        )
        self.btn_stop.pack(side="left", padx=5)

        settings_frame = ctk.CTkFrame(self.right_frame)
        settings_frame.pack(fill="x", padx=10, pady=5)

        # 標題
        settings_title = ctk.CTkLabel(
            settings_frame,
            text="默書與語音設置",
            font=("Arial", 16, "bold")
        )
        settings_title.pack(anchor="w", padx=10, pady=5)

        # 設置主內容區
        settings_content = ctk.CTkFrame(settings_frame, fg_color="transparent")
        settings_content.pack(fill="x", padx=5, pady=5)

        # 創建兩個子框架，左右分佈
        settings_frame_left = ctk.CTkFrame(settings_content, fg_color="transparent")
        settings_frame_left.pack(side="left", fill="both", expand=True, padx=5, pady=5)

        settings_frame_right = ctk.CTkFrame(settings_content, fg_color="transparent")
        settings_frame_right.pack(side="right", fill="both", expand=True, padx=5, pady=5)

        # === 左側：默書設置 ===
        # 添加標題
        dictation_title = ctk.CTkLabel(
            settings_frame_left,
            text="默書設置",
            font=("Arial", 14, "bold")
        )
        dictation_title.pack(anchor="w", padx=5, pady=5)

        # 在 setup_ui 方法中，修改分割設置部分

        # 分割設置
        # 分割設置
        split_frame = ctk.CTkFrame(settings_frame_left, fg_color="transparent")
        split_frame.pack(fill="x", padx=5, pady=3)

        # 分割模式變量
        self.split_mode = ctk.StringVar(value="phrase")

        split_label = ctk.CTkLabel(split_frame, text="分割方式:", anchor="w")
        split_label.pack(side="left", padx=5)

        sentence_radio = ctk.CTkRadioButton(
            split_frame,
            text="按句子分割",
            variable=self.split_mode,
            value="sentence"
        )
        sentence_radio.pack(side="left", padx=10)

        phrase_radio = ctk.CTkRadioButton(
            split_frame,
            text="按短語分割",
            variable=self.split_mode,
            value="phrase"
        )
        phrase_radio.pack(side="left", padx=10)

        # 按字數分割選項 - 整合佈局
        char_count_frame = ctk.CTkFrame(split_frame, fg_color="transparent")
        char_count_frame.pack(side="left", padx=10)

        char_count_radio = ctk.CTkRadioButton(
            char_count_frame,
            text="按字數分割",
            variable=self.split_mode,
            value="char_count"
        )
        char_count_radio.pack(side="left", padx=0)

        # 字數輸入框 - 緊接在按鈕後面
        char_count_entry = ctk.CTkEntry(
            char_count_frame,
            width=40,
            textvariable=self.char_count_var
        )
        char_count_entry.pack(side="left", padx=5)

        # 重複播放設置
        repeat_frame = ctk.CTkFrame(settings_frame_left, fg_color="transparent")
        repeat_frame.pack(fill="x", padx=5, pady=3)

        # 重複次數
        count_label = ctk.CTkLabel(repeat_frame, text="重複次數:", anchor="w")
        count_label.pack(side="left", padx=5)

        count_spinbox = ctk.CTkOptionMenu(
            repeat_frame,
            values=["1", "2", "3", "4", "5"],
            command=lambda choice: self.repeat_count_var.set(int(choice))
        )
        count_spinbox.set(str(self.repeat_count_var.get()))
        count_spinbox.pack(side="left", padx=10)

        # 間隔時間
        delay_label = ctk.CTkLabel(repeat_frame, text="間隔秒數:", anchor="w")
        delay_label.pack(side="left", padx=5)

        delay_spinbox = ctk.CTkOptionMenu(
            repeat_frame,
            values=["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
            command=lambda choice: self.repeat_delay_var.set(int(choice))
        )
        delay_spinbox.set(str(self.repeat_delay_var.get()))
        delay_spinbox.pack(side="left", padx=10)

        # 將朗讀標點符號選項移到這裡
        punctuation_frame = ctk.CTkFrame(settings_frame_left, fg_color="transparent")
        punctuation_frame.pack(fill="x", padx=5, pady=3)

        self.read_punctuation = ctk.BooleanVar(value=False)
        punctuation_check = ctk.CTkCheckBox(
            punctuation_frame,
            text="朗讀標點符號",
            variable=self.read_punctuation
        )
        punctuation_check.pack(side="left", padx=5)

        # 添加語速控制到默書設置
        speed_frame = ctk.CTkFrame(settings_frame_left, fg_color="transparent")
        speed_frame.pack(fill="x", padx=5, pady=3)

        speed_label = ctk.CTkLabel(speed_frame, text="語速控制:", anchor="w")
        speed_label.pack(side="left", padx=5)

        self.speed_scale = ctk.CTkSlider(
            speed_frame,
            from_=50,
            to=300,
            number_of_steps=25,
            width=150
        )
        self.speed_scale.set(100)  # 默認語速
        self.speed_scale.pack(side="left", padx=5, pady=5)

        self.speed_value_label = ctk.CTkLabel(speed_frame, text="100%", width=40)
        self.speed_value_label.pack(side="left", padx=5)

        # 綁定滑桿值變化
        self.speed_scale.configure(command=self.update_speed_label)

        # === 右側：語音設置 ===
        # 添加標題
        voice_title = ctk.CTkLabel(
            settings_frame_right,
            text="語音設置",
            font=("Arial", 14, "bold")
        )
        voice_title.pack(anchor="w", padx=5, pady=5)

        # 語言選擇
        lang_frame = ctk.CTkFrame(settings_frame_right, fg_color="transparent")
        lang_frame.pack(fill="x", padx=5, pady=3)

        lang_label = ctk.CTkLabel(lang_frame, text="語言:", anchor="w", width=40)
        lang_label.pack(side="left", padx=5)

        # 使用RadioButton代替Radiobutton
        rb_cantonese = ctk.CTkRadioButton(
            lang_frame,
            text="廣東話",
            variable=self.language_var,
            value="zh-HK",
            command=self.update_voice_dropdown
        )
        rb_cantonese.pack(side="left", padx=5)

        rb_mandarin = ctk.CTkRadioButton(
            lang_frame,
            text="普通話",
            variable=self.language_var,
            value="zh-CN",
            command=self.update_voice_dropdown
        )
        rb_mandarin.pack(side="left", padx=5)

        rb_english = ctk.CTkRadioButton(
            lang_frame,
            text="英文",
            variable=self.language_var,
            value="en",
            command=self.update_voice_dropdown
        )
        rb_english.pack(side="left", padx=5)

        # 語音選擇
        voice_frame = ctk.CTkFrame(settings_frame_right, fg_color="transparent")
        voice_frame.pack(fill="x", padx=5, pady=3)

        voice_label = ctk.CTkLabel(voice_frame, text="語音:", anchor="w", width=40)
        voice_label.pack(side="left", padx=5)

        # 語音下拉菜單
        self.voice_dropdown = ctk.CTkOptionMenu(
            voice_frame,
            width=200,
            dynamic_resizing=False,
            command=self.on_voice_selected
        )
        self.voice_dropdown.pack(side="left", padx=5)

        # 語音測試按鈕
        test_voice_btn = ctk.CTkButton(
            voice_frame,
            text="測試",
            command=self.test_selected_voice,
            width=60
        )
        test_voice_btn.pack(side="left", padx=5)

        # 語音提示
        tip_frame = ctk.CTkFrame(settings_frame_right, fg_color="transparent")
        tip_frame.pack(fill="x", padx=5, pady=3)

        tip_label = ctk.CTkLabel(
            tip_frame,
            text="提示: 如文章有中英夾雜，請選用廣東話",
            text_color=("#3B88C3", "#6BA9E6"),
            font=("Arial", 12)
        )
        tip_label.pack(pady=2)

        # 【新增】按鍵設定按鈕
        key_settings_frame = ctk.CTkFrame(settings_frame_right, fg_color="transparent")
        key_settings_frame.pack(fill="x", padx=5, pady=10)

        key_settings_btn = ctk.CTkButton(
            key_settings_frame,
            text="⌨️ 按鍵設定",
            command=self.show_key_bindings_dialog,
            width=120,
            fg_color="#607D8B",
            hover_color="#455A64"
        )
        key_settings_btn.pack(side="left", padx=5)

        help_btn = ctk.CTkButton(
            voice_frame,
            text="?",
            command=self.show_voice_help,
            width=30,
            height=30,
            corner_radius=15
        )
        help_btn.pack(side="left", padx=5)

        # 默書按鈕
        self.dictation_button = ctk.CTkButton(
            self.right_frame,
            text="開始默書",
            command=self.start_dictation,
            height=40,
            fg_color="#2196F3",
            hover_color="#1976D2",
            font=("Arial", 15, "bold")
        )
        self.dictation_button.pack(side="bottom", padx=10, pady=15)

        # 初始更新語音下拉菜單
        self.update_voice_dropdown()

    def show_voice_help(self):
        """顯示如何安裝 Windows 系統語音的說明"""
        help_text = """
    如何安裝 Windows 系統語音:

    1. 打開 Windows 設定 (按 Win+I)
    2. 點擊「時間和語言」
    3. 點擊「語言」或「語言和地區」
    4. 點擊「新增語言」
    5. 添加以下語言並安裝語音套件:
       - 英文 (美國) - 獲取英文語音
       - 中文 (香港特別行政區) - 獲取廣東話語音
       - 中文 (簡體) - 獲取普通話語音

    安裝完成後，重新啟動程式即可使用系統語音。
        """
        messagebox.showinfo("添加系統語音", help_text)

    # ==================== 按鍵設定功能 ====================

    def get_key_bindings_file(self):
        """獲取按鍵設定檔案路徑 - 【修復】支援打包後的 exe 環境"""
        if getattr(sys, 'frozen', False):
            # 打包後的環境：用 exe 所在目錄
            app_dir = os.path.dirname(sys.executable)
        else:
            # 開發環境：用腳本所在目錄
            app_dir = os.path.dirname(os.path.abspath(__file__))

        config_path = os.path.join(app_dir, "key_bindings.json")
        print(f"按鍵設定檔案路徑: {config_path}")
        return config_path

    def load_key_bindings(self):
        """載入按鍵設定"""
        try:
            config_file = self.get_key_bindings_file()
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    saved_bindings = json.load(f)
                    self.key_bindings.update(saved_bindings)
                    print(f"已載入按鍵設定: {self.key_bindings}")
            else:
                print(f"按鍵設定檔案不存在，使用預設值: {config_file}")
        except Exception as e:
            print(f"載入按鍵設定時出錯: {str(e)}")
            traceback.print_exc()

    def save_key_bindings(self):
        """保存按鍵設定 - 【修復】加入更多調試信息"""
        try:
            config_file = self.get_key_bindings_file()
            print(f"正在保存按鍵設定到: {config_file}")

            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(self.key_bindings, f, ensure_ascii=False, indent=2)

            # 驗證檔案是否成功創建
            if os.path.exists(config_file):
                print(f"✓ 按鍵設定已成功保存到: {config_file}")
                print(f"  設定內容: {self.key_bindings}")
            else:
                print(f"✗ 警告：檔案保存後找不到: {config_file}")

        except PermissionError as e:
            print(f"✗ 保存按鍵設定失敗（權限不足）: {str(e)}")
            print(f"  請確保程式有寫入權限到: {os.path.dirname(config_file)}")
        except Exception as e:
            print(f"✗ 保存按鍵設定時出錯: {str(e)}")
            traceback.print_exc()

    def show_key_bindings_dialog(self):
        """顯示按鍵設定視窗 - 【改進版】使用按鍵捕捉方式"""
        # 創建設定視窗
        self.key_dialog = ctk.CTkToplevel(self.root)
        self.key_dialog.title("按鍵設定")
        self.key_dialog.geometry("500x500")  # 【修改】加大視窗高度
        self.key_dialog.resizable(True, True)  # 【修改】允許調整大小
        self.key_dialog.transient(self.root)
        self.key_dialog.grab_set()

        # 置中顯示
        self.key_dialog.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() // 2) - 250
        y = self.root.winfo_y() + (self.root.winfo_height() // 2) - 250
        self.key_dialog.geometry(f"+{x}+{y}")

        # 按鍵顯示名稱對照
        self.key_display_names = {
            "space": "Space（空格鍵）",
            "Return": "Enter",
            "Tab": "Tab",
            "BackSpace": "Backspace（退格鍵）",
            "Delete": "Delete",
            "Insert": "Insert",
            "Home": "Home",
            "End": "End",
            "Prior": "Page Up",
            "Next": "Page Down",
            "Up": "↑（上）",
            "Down": "↓（下）",
            "Left": "←（左）",
            "Right": "→（右）",
            "Escape": "Esc",
            "Shift_L": "Shift（左）",
            "Shift_R": "Shift（右）"
        }

        # 禁止使用的按鍵（系統保留）
        self.forbidden_keys = [
            "Escape",  # 結束默書
            "Up", "Down",  # 調整重複次數
            "Left", "Right",  # 調整語速
            "F11", "F12",  # 全螢幕
            "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10",  # 系統功能鍵
            "Control_L", "Control_R", "Alt_L", "Alt_R",  # 修飾鍵
            "Caps_Lock", "Num_Lock", "Scroll_Lock"  # 鎖定鍵
        ]

        # 標題
        title_label = ctk.CTkLabel(
            self.key_dialog,
            text="自定義默書模式按鍵",
            font=("Arial", 16, "bold")
        )
        title_label.pack(pady=15)

        # 說明
        info_label = ctk.CTkLabel(
            self.key_dialog,
            text="點擊輸入框，然後按下想要設定的按鍵",
            font=("Arial", 12),
            text_color="gray"
        )
        info_label.pack(pady=5)

        # 按鍵設定區域
        settings_frame = ctk.CTkFrame(self.key_dialog)
        settings_frame.pack(fill="x", padx=20, pady=10)

        # 創建按鍵設定行
        self.key_entries = {}  # 存儲 Entry 控件
        self.key_values = {}  # 存儲當前按鍵值（實際按鍵代碼）
        self.active_entry = None  # 當前正在設定的 Entry

        key_settings = [
            ("play_next", "播放下一句:"),
            ("replay_current", "重播當前句:"),
            ("replay_previous", "重播上一句:"),
            ("restart", "重新開始:")
        ]

        for key_id, label_text in key_settings:
            row_frame = ctk.CTkFrame(settings_frame, fg_color="transparent")
            row_frame.pack(fill="x", padx=10, pady=10)

            label = ctk.CTkLabel(row_frame, text=label_text, width=120, anchor="w", font=("Arial", 13))
            label.pack(side="left", padx=5)

            # 獲取當前設定的按鍵
            current_key = self.key_bindings.get(key_id, "space")
            self.key_values[key_id] = current_key

            # 獲取顯示名稱
            display_name = self.key_display_names.get(current_key,
                                                      current_key.upper() if len(current_key) == 1 else current_key)

            # 創建 Entry 框（只讀，用於顯示和捕捉按鍵）
            entry = ctk.CTkEntry(
                row_frame,
                width=200,
                height=35,
                font=("Arial", 12),
                justify="center"
            )
            entry.insert(0, display_name)
            entry.configure(state="readonly")
            entry.pack(side="left", padx=10)

            # 創建「設定」按鈕
            set_btn = ctk.CTkButton(
                row_frame,
                text="設定",
                width=60,
                height=35,
                command=lambda e=entry, k=key_id: self.start_key_capture(e, k)
            )
            set_btn.pack(side="left", padx=5)

            self.key_entries[key_id] = entry

        # 提示訊息
        hint_frame = ctk.CTkFrame(self.key_dialog, fg_color="transparent")
        hint_frame.pack(fill="x", padx=20, pady=5)

        hint_label = ctk.CTkLabel(
            hint_frame,
            text="提示：方向鍵、Esc、F11/F12 為系統保留，不可設定",
            font=("Arial", 11),
            text_color="#FF9800"
        )
        hint_label.pack()

        # 狀態標籤（顯示捕捉狀態）
        self.capture_status_label = ctk.CTkLabel(
            self.key_dialog,
            text="",
            font=("Arial", 12, "bold"),
            text_color="#2196F3"
        )
        self.capture_status_label.pack(pady=5)

        # 【修改】按鈕區域放到底部
        button_frame = ctk.CTkFrame(self.key_dialog, fg_color="transparent")
        button_frame.pack(side="bottom", fill="x", padx=20, pady=20)

        # 重置為預設按鈕
        reset_btn = ctk.CTkButton(
            button_frame,
            text="重置為預設",
            command=self.reset_key_bindings,
            width=100,
            height=40,
            fg_color="#FF9800",
            hover_color="#F57C00"
        )
        reset_btn.pack(side="left", padx=10)

        # 取消按鈕
        cancel_btn = ctk.CTkButton(
            button_frame,
            text="取消",
            command=self.key_dialog.destroy,
            width=80,
            height=40,
            fg_color="#9E9E9E",
            hover_color="#757575"
        )
        cancel_btn.pack(side="right", padx=10)

        # 【修改】保存按鈕更大更明顯
        save_btn = ctk.CTkButton(
            button_frame,
            text="💾 保存設定",
            command=self.apply_key_bindings,
            width=120,
            height=40,
            fg_color="#4CAF50",
            hover_color="#388E3C",
            font=("Arial", 13, "bold")
        )
        save_btn.pack(side="right", padx=10)

    def start_key_capture(self, entry, key_id):
        """開始捕捉按鍵"""
        self.active_entry = entry
        self.active_key_id = key_id

        # 更新狀態提示
        self.capture_status_label.configure(text="⌨️ 請按下要設定的按鍵...")

        # 高亮當前 Entry
        entry.configure(state="normal")
        entry.delete(0, "end")
        entry.insert(0, "等待按鍵...")
        entry.configure(state="readonly")

        # 綁定按鍵事件到對話框
        self.key_dialog.bind("<Key>", self.on_key_pressed)
        self.key_dialog.focus_set()

    def on_key_pressed(self, event):
        """處理按鍵按下事件"""
        if not self.active_entry:
            return

        key_code = event.keysym
        print(f"捕捉到按鍵: {key_code}")

        # 檢查是否為禁止的按鍵
        if key_code in self.forbidden_keys:
            self.capture_status_label.configure(
                text=f"❌ 「{key_code}」為系統保留按鍵，不可使用",
                text_color="#F44336"
            )
            # 恢復原本的顯示
            original_key = self.key_values.get(self.active_key_id, "space")
            display_name = self.key_display_names.get(original_key,
                                                      original_key.upper() if len(original_key) == 1 else original_key)
            self.active_entry.configure(state="normal")
            self.active_entry.delete(0, "end")
            self.active_entry.insert(0, display_name)
            self.active_entry.configure(state="readonly")
            return

        # 檢查是否與其他功能重複
        for other_key_id, other_key_code in self.key_values.items():
            if other_key_id != self.active_key_id and other_key_code == key_code:
                # 找出重複的功能名稱
                function_names = {
                    "play_next": "播放下一句",
                    "replay_current": "重播當前句",
                    "replay_previous": "重播上一句",
                    "restart": "重新開始"
                }
                conflict_name = function_names.get(other_key_id, other_key_id)

                self.capture_status_label.configure(
                    text=f"❌ 此按鍵已被「{conflict_name}」使用",
                    text_color="#F44336"
                )
                # 恢復原本的顯示
                original_key = self.key_values.get(self.active_key_id, "space")
                display_name = self.key_display_names.get(original_key, original_key.upper() if len(
                    original_key) == 1 else original_key)
                self.active_entry.configure(state="normal")
                self.active_entry.delete(0, "end")
                self.active_entry.insert(0, display_name)
                self.active_entry.configure(state="readonly")
                return

        # 按鍵有效，更新設定
        self.key_values[self.active_key_id] = key_code

        # 獲取顯示名稱
        display_name = self.key_display_names.get(key_code, key_code.upper() if len(key_code) == 1 else key_code)

        # 更新 Entry 顯示
        self.active_entry.configure(state="normal")
        self.active_entry.delete(0, "end")
        self.active_entry.insert(0, display_name)
        self.active_entry.configure(state="readonly")

        # 更新狀態提示
        self.capture_status_label.configure(
            text=f"✓ 已設定為「{display_name}」",
            text_color="#4CAF50"
        )

        # 解除按鍵綁定
        self.key_dialog.unbind("<Key>")
        self.active_entry = None

    def apply_key_bindings(self):
        """應用並保存按鍵設定 - 【改進版】配合按鍵捕捉介面"""
        try:
            # 直接使用 key_values 中的按鍵代碼
            for key_id, key_code in self.key_values.items():
                self.key_bindings[key_id] = key_code

            # 保存設定
            self.save_key_bindings()

            # 關閉視窗
            self.key_dialog.destroy()

            messagebox.showinfo("成功", "按鍵設定已保存！\n新設定將在下次開始默書時生效。")

        except Exception as e:
            print(f"應用按鍵設定時出錯: {str(e)}")
            traceback.print_exc()
            messagebox.showerror("錯誤", f"保存設定時出錯: {str(e)}")

    def reset_key_bindings(self):
        """重置按鍵為預設值 - 【改進版】配合按鍵捕捉介面"""
        default_bindings = {
            "play_next": "space",
            "replay_current": "End",
            "replay_previous": "BackSpace",
            "restart": "Home"
        }

        # 更新 key_values 和 Entry 顯示
        for key_id, key_code in default_bindings.items():
            self.key_values[key_id] = key_code

            if key_id in self.key_entries:
                display_name = self.key_display_names.get(key_code,
                                                          key_code.upper() if len(key_code) == 1 else key_code)
                entry = self.key_entries[key_id]
                entry.configure(state="normal")
                entry.delete(0, "end")
                entry.insert(0, display_name)
                entry.configure(state="readonly")

        # 更新狀態提示
        if hasattr(self, 'capture_status_label'):
            self.capture_status_label.configure(
                text="✓ 已重置為預設按鍵",
                text_color="#4CAF50"
            )

        print("已重置按鍵設定為預設值")

    # ==================== 按鍵設定功能結束 ====================

    def clean_ocr_text(self, text):
        """清理 OCR 識別出的文字，改善段落格式"""
        # 先去除多餘空白行
        text = re.sub(r'\n\s*\n', '\n\n', text)

        # 合併單行（非段落結束的換行）
        # 假設段落結尾通常有句號、問號、驚嘆號等
        text = re.sub(r'([^。？！.!?])\n([^\n])', r'\1 \2', text)

        return text

    def save_text(self):
        """儲存當前文字到文件"""
        try:
            # 獲取當前文字
            text_content = self.text_box.get("0.0", "end").strip()
            if not text_content:
                messagebox.showwarning("警告", "沒有文字可以儲存")
                return

            # 創建儲存目錄 - 使用正確的路徑
            if getattr(sys, 'frozen', False):
                # 使用應用程序所在目錄
                save_dir = os.path.join(os.path.dirname(sys.executable), "saved_texts")
            else:
                # 開發環境使用原路徑
                save_dir = os.path.join(self.app_dir, "saved_texts")

            # 確保目錄存在
            if not os.path.exists(save_dir):
                try:
                    os.makedirs(save_dir)
                    print(f"已創建儲存目錄: {save_dir}")
                except Exception as e:
                    print(f"創建目錄失敗: {str(e)}")
                    # 如果無法創建指定目錄，使用用戶文件夾的Documents目錄
                    import pathlib
                    save_dir = os.path.join(pathlib.Path.home(), "Documents", "默書輔助程式")
                    os.makedirs(save_dir, exist_ok=True)
                    print(f"改用備用儲存目錄: {save_dir}")

            # 創建檔案名稱選擇對話框
            save_dialog = ctk.CTkToplevel(self.root)
            save_dialog.title("儲存文字")
            save_dialog.geometry("400x200")
            save_dialog.resizable(False, False)

            # 設為模態對話框
            save_dialog.transient(self.root)
            save_dialog.grab_set()

            # 計算對話框置中位置
            window_x = self.root.winfo_rootx() + (self.root.winfo_width() // 2) - 200
            window_y = self.root.winfo_rooty() + (self.root.winfo_height() // 2) - 100
            save_dialog.geometry(f"+{window_x}+{window_y}")

            # 創建對話框內容
            frame = ctk.CTkFrame(save_dialog)
            frame.pack(fill="both", expand=True, padx=20, pady=20)

            # 提示標籤
            hint_label = ctk.CTkLabel(
                frame,
                text="請輸入文件名稱:",
                font=("Arial", 14)
            )
            hint_label.pack(pady=10)

            # 檔案名稱輸入框
            filename_var = ctk.StringVar()
            filename_entry = ctk.CTkEntry(
                frame,
                width=300,
                textvariable=filename_var
            )
            filename_entry.pack(pady=10)

            # 預設填入日期時間作為檔案名
            from datetime import datetime
            default_filename = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename_var.set(default_filename)

            # 按鈕框架
            btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
            btn_frame.pack(pady=15)

            # 確認按鈕
            def confirm_save():
                filename = filename_var.get().strip()
                if not filename:
                    messagebox.showerror("錯誤", "檔案名稱不能為空")
                    return

                # 自動添加.txt副檔名
                if not filename.endswith(".txt"):
                    filename += ".txt"

                # 完整檔案路徑
                file_path = os.path.join(save_dir, filename)

                # 檢查檔案是否存在
                if os.path.exists(file_path):
                    confirm = messagebox.askyesno("確認覆蓋", f"檔案 {filename} 已存在，是否覆蓋?")
                    if not confirm:
                        return

                # 儲存文字到檔案
                try:
                    with open(file_path, "w", encoding="utf-8") as f:
                        f.write(text_content)

                    messagebox.showinfo("成功", f"文字已儲存至 {filename}\n保存位置: {save_dir}")
                    save_dialog.destroy()
                except Exception as e:
                    messagebox.showerror("儲存錯誤", f"儲存時發生錯誤: {str(e)}")

            confirm_btn = ctk.CTkButton(
                btn_frame,
                text="確認儲存",
                command=confirm_save,
                width=120,
                fg_color="#4CAF50",
                hover_color="#3d8b40"
            )
            confirm_btn.pack(side="left", padx=10)

            # 取消按鈕
            cancel_btn = ctk.CTkButton(
                btn_frame,
                text="取消",
                command=save_dialog.destroy,
                width=120,
                fg_color="#F44336",
                hover_color="#D32F2F"
            )
            cancel_btn.pack(side="left", padx=10)

            # 設置預設焦點在輸入框
            filename_entry.focus_set()

        except Exception as e:
            messagebox.showerror("錯誤", f"儲存文字時發生錯誤: {str(e)}")
            print(f"儲存文字錯誤詳情: {str(e)}")
            traceback.print_exc()

    def load_text(self):
        """從檔案載入文字"""
        try:
            # 檢查儲存目錄
            possible_dirs = []

            # 應用程序目錄
            if getattr(sys, 'frozen', False):
                # 可執行文件所在目錄
                app_text_dir = os.path.join(os.path.dirname(sys.executable), "saved_texts")
                possible_dirs.append(app_text_dir)
            else:
                # 開發環境目錄
                app_text_dir = os.path.join(self.app_dir, "saved_texts")
                possible_dirs.append(app_text_dir)

            # 用戶文件夾
            try:
                import pathlib
                user_doc_dir = os.path.join(pathlib.Path.home(), "Documents", "默書輔助程式")
                possible_dirs.append(user_doc_dir)
            except:
                pass

            # 嘗試臨時目錄
            temp_text_dir = os.path.join(tempfile.gettempdir(), "Aly&Adr默書輔助程式", "saved_texts")
            possible_dirs.append(temp_text_dir)

            # 找到第一個存在的目錄，或創建一個
            save_dir = None
            for dir_path in possible_dirs:
                if os.path.exists(dir_path):
                    save_dir = dir_path
                    print(f"找到文字儲存目錄: {save_dir}")
                    break

            # 如果沒有找到任何目錄，創建一個
            if save_dir is None:
                save_dir = app_text_dir
                os.makedirs(save_dir, exist_ok=True)
                print(f"創建新的文字儲存目錄: {save_dir}")
                messagebox.showinfo("提示", "找不到已儲存的文字，已創建儲存目錄")
                return

            # 獲取儲存目錄中的所有.txt檔案
            text_files = [f for f in os.listdir(save_dir) if f.endswith(".txt")]

            if not text_files:
                messagebox.showinfo("提示", f"在 {save_dir} 中找不到已儲存的文字檔案")
                return

            # 創建檔案選擇對話框
            load_dialog = ctk.CTkToplevel(self.root)
            load_dialog.title("載入文字")
            load_dialog.geometry("500x400")
            load_dialog.resizable(False, False)

            # 設為模態對話框
            load_dialog.transient(self.root)
            load_dialog.grab_set()

            # 計算對話框置中位置
            window_x = self.root.winfo_rootx() + (self.root.winfo_width() // 2) - 250
            window_y = self.root.winfo_rooty() + (self.root.winfo_height() // 2) - 200
            load_dialog.geometry(f"+{window_x}+{window_y}")

            # 創建對話框內容
            frame = ctk.CTkFrame(load_dialog)
            frame.pack(fill="both", expand=True, padx=20, pady=20)

            # 提示標籤
            hint_label = ctk.CTkLabel(
                frame,
                text=f"選擇要載入的文字檔案: (路徑: {save_dir})",
                font=("Arial", 14)
            )
            hint_label.pack(pady=10)

            # 文件列表框架
            list_frame = ctk.CTkFrame(frame)
            list_frame.pack(fill="both", expand=True, padx=10, pady=10)

            # 文件列表
            import datetime

            # 用於存儲檔案資訊的列表
            file_info_list = []

            # 獲取檔案的創建/修改時間和大小
            for filename in text_files:
                file_path = os.path.join(save_dir, filename)
                try:
                    mod_time = os.path.getmtime(file_path)
                    mod_time_str = datetime.datetime.fromtimestamp(mod_time).strftime("%Y-%m-%d %H:%M:%S")

                    # 獲取檔案大小
                    file_size = os.path.getsize(file_path)
                    if file_size < 1024:
                        size_str = f"{file_size} B"
                    else:
                        size_str = f"{file_size / 1024:.1f} KB"

                    # 嘗試讀取檔案的前30個字作為預覽
                    try:
                        with open(file_path, "r", encoding="utf-8") as f:
                            preview = f.read(30)
                            if len(preview) == 30:
                                preview += "..."
                    except:
                        preview = "(無法讀取預覽)"

                    # 添加到檔案資訊列表
                    file_info_list.append({
                        "filename": filename,
                        "mod_time": mod_time,  # 用於排序
                        "mod_time_str": mod_time_str,
                        "size": size_str,
                        "preview": preview
                    })

                except Exception as e:
                    print(f"獲取檔案 {filename} 資訊時出錯: {str(e)}")

            # 按修改時間排序，最新的在前面
            file_info_list.sort(key=lambda x: x["mod_time"], reverse=True)

            # 創建滾動區域
            scrollable_frame = ctk.CTkScrollableFrame(list_frame, width=440, height=200)
            scrollable_frame.pack(fill="both", expand=True)

            # 選擇變數
            selected_file_var = ctk.StringVar()

            # 添加檔案按鈕到滾動區域
            for file_info in file_info_list:
                filename = file_info["filename"]

                # 創建檔案項目框架
                file_item_frame = ctk.CTkFrame(scrollable_frame, fg_color=("gray90", "gray20"), corner_radius=6)
                file_item_frame.pack(fill="x", padx=5, pady=5)

                # 檔案選擇單選按鈕
                radio_btn = ctk.CTkRadioButton(
                    file_item_frame,
                    text="",
                    variable=selected_file_var,
                    value=filename
                )
                radio_btn.pack(side="left", padx=10)

                # 檔案資訊框架
                info_frame = ctk.CTkFrame(file_item_frame, fg_color="transparent")
                info_frame.pack(side="left", fill="x", expand=True, padx=5)

                # 檔案名稱
                name_label = ctk.CTkLabel(
                    info_frame,
                    text=filename,
                    anchor="w",
                    font=("Arial", 12, "bold")
                )
                name_label.pack(anchor="w")

                # 檔案資訊
                info_label = ctk.CTkLabel(
                    info_frame,
                    text=f"修改時間: {file_info['mod_time_str']} | 大小: {file_info['size']}",
                    anchor="w",
                    font=("Arial", 10)
                )
                info_label.pack(anchor="w")

                # 檔案預覽
                preview_label = ctk.CTkLabel(
                    info_frame,
                    text=f"預覽: {file_info['preview']}",
                    anchor="w",
                    font=("Arial", 10),
                    text_color=("gray50", "gray70")
                )
                preview_label.pack(anchor="w")

                # 設定第一個檔案為預設選擇
                if file_info == file_info_list[0]:
                    selected_file_var.set(filename)
                    radio_btn.select()

            # 按鈕框架
            btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
            btn_frame.pack(pady=15)

            # 確認按鈕
            def confirm_load():
                selected_file = selected_file_var.get()
                if not selected_file:
                    messagebox.showerror("錯誤", "請選擇一個檔案")
                    return

                # 完整檔案路徑
                file_path = os.path.join(save_dir, selected_file)

                # 載入文字
                try:
                    self.load_text_with_numbers(file_path)
                    messagebox.showinfo("成功", f"成功載入文字從 {selected_file}")
                    load_dialog.destroy()
                except Exception as e:
                    messagebox.showerror("載入錯誤", f"載入文字時發生錯誤: {str(e)}")

            confirm_btn = ctk.CTkButton(
                btn_frame,
                text="確認載入",
                command=confirm_load,
                width=120,
                fg_color="#4CAF50",
                hover_color="#3d8b40"
            )
            confirm_btn.pack(side="left", padx=10)

            # 刪除按鈕
            def delete_file():
                selected_file = selected_file_var.get()
                if not selected_file:
                    messagebox.showerror("錯誤", "請選擇一個檔案")
                    return

                # 確認是否刪除
                confirm = messagebox.askyesno("確認刪除", f"確定要刪除 {selected_file} 嗎？此操作無法復原。")
                if not confirm:
                    return

                # 完整檔案路徑
                file_path = os.path.join(save_dir, selected_file)

                # 刪除檔案
                try:
                    os.remove(file_path)
                    messagebox.showinfo("成功", f"成功刪除 {selected_file}")

                    # 關閉對話框，重新開啟以更新列表
                    load_dialog.destroy()
                    self.load_text()
                except Exception as e:
                    messagebox.showerror("刪除錯誤", f"刪除檔案時發生錯誤: {str(e)}")

            delete_btn = ctk.CTkButton(
                btn_frame,
                text="刪除文件",
                command=delete_file,
                width=120,
                fg_color="#F44336",
                hover_color="#D32F2F"
            )
            delete_btn.pack(side="left", padx=10)

            # 取消按鈕
            cancel_btn = ctk.CTkButton(
                btn_frame,
                text="取消",
                command=load_dialog.destroy,
                width=120,
                fg_color="#9E9E9E",
                hover_color="#757575"
            )
            cancel_btn.pack(side="left", padx=10)

        except Exception as e:
            messagebox.showerror("錯誤", f"載入文字時發生錯誤: {str(e)}")
            print(f"載入文字錯誤詳情: {str(e)}")
            traceback.print_exc()

    def update_speed_label(self, value):
        """更新語速顯示標籤"""
        self.speed_value_label.configure(text=f"{int(value)}%")

    def take_photo(self):
        try:
            # 打開攝像頭
            cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                messagebox.showerror("錯誤", "無法打開攝像頭")
                return

            # 建立一個簡單的預覽窗口
            preview_window = ctk.CTkToplevel(self.root)
            preview_window.title("拍照預覽")
            preview_window.geometry("640x720")
            preview_window.resizable(False, False)  # 固定視窗大小

            # 設定置頂，確保視窗在最前面
            preview_window.attributes('-topmost', True)
            preview_window.focus_force()  # 強制獲取焦點
            preview_window.grab_set()  # 設置為模態視窗，阻止與其他視窗的交互

            # 計算居中位置 (相對於主螢幕)
            screen_width = preview_window.winfo_screenwidth()
            screen_height = preview_window.winfo_screenheight()
            position_x = int(screen_width / 2 - 640 / 2)
            position_y = int(screen_height / 2 - 720 / 2)
            preview_window.geometry(f"+{position_x}+{position_y}")  # 設置位置

            # 預覽框架
            frame_preview = ctk.CTkFrame(preview_window)
            frame_preview.pack(fill="both", expand=True, padx=10, pady=10)

            # 預覽標籤 (使用普通的tk.Label，因為CTkLabel不支持顯示圖像)
            preview_label = tk.Label(frame_preview)
            preview_label.pack(fill="both", expand=True)

            # 底部按鈕
            btn_frame = ctk.CTkFrame(preview_window)
            btn_frame.pack(side="bottom", fill="x", padx=10, pady=10)

            # 使用共享變量存儲拍照狀態和最後一幀
            shared_data = {"capture_flag": False, "last_frame": None}

            # 拍照按鈕功能
            def capture_image():
                shared_data["capture_flag"] = True

                # 直接處理當前幀
                if shared_data["last_frame"] is not None:
                    # 保存圖像
                    timestamp = int(time.time())
                    image_filename = f"capture_{timestamp}.jpg"
                    image_path = os.path.join(self.temp_images_dir, image_filename)

                    cv2.imwrite(image_path, shared_data["last_frame"])
                    print(f"照片已保存到: {image_path}")

                    # 設置圖像路徑
                    self.image_path = image_path

                    # 在主線程中更新界面
                    self.root.after(100, lambda: self.display_image(image_path))

                    # 關閉預覽窗口
                    preview_window.grab_release()  # 釋放模態狀態
                    preview_window.destroy()

            # 建立拍照按鈕
            btn_capture = ctk.CTkButton(
                btn_frame,
                text="拍照",
                command=capture_image,
                width=150,
                height=40,
                fg_color="#4CAF50",
                hover_color="#3d8b40",
                font=("Arial", 14, "bold")
            )
            btn_capture.pack(side="left", padx=20, pady=10)

            btn_cancel = ctk.CTkButton(
                btn_frame,
                text="取消",
                command=lambda: (preview_window.grab_release(), preview_window.destroy()),
                width=150,
                height=40,
                fg_color="#F44336",
                hover_color="#D32F2F",
                font=("Arial", 14, "bold")
            )
            btn_cancel.pack(side="right", padx=20, pady=10)

            # 增加提示文字
            hint_label = ctk.CTkLabel(
                btn_frame,
                text="點擊「拍照」按鈕拍攝圖像",
                font=("Arial", 12)
            )
            hint_label.pack(pady=5)

            # 預覽循環
            def update_preview():
                if not preview_window.winfo_exists():
                    cap.release()
                    return

                ret, frame = cap.read()
                if not ret:
                    messagebox.showerror("錯誤", "無法讀取攝像頭圖像")
                    preview_window.grab_release()
                    preview_window.destroy()
                    return

                # 保存當前幀
                shared_data["last_frame"] = frame

                # 轉換圖像格式以在tkinter中顯示
                cv_image = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                pil_image = Image.fromarray(cv_image)
                tk_image = ImageTk.PhotoImage(image=pil_image)

                preview_label.configure(image=tk_image)
                preview_label.image = tk_image  # 保持引用

                # 如果已經點擊拍照按鈕，則停止更新
                if not shared_data["capture_flag"]:
                    preview_window.after(30, update_preview)  # 約30fps

            # 開始預覽
            update_preview()

            # 確保在窗口關閉時釋放攝像頭
            def on_closing():
                cap.release()
                preview_window.grab_release()
                preview_window.destroy()

            preview_window.protocol("WM_DELETE_WINDOW", on_closing)

        except Exception as e:
            messagebox.showerror("錯誤", f"拍照過程中發生錯誤: {str(e)}")
            print(f"拍照錯誤詳情: {str(e)}")
            if 'cap' in locals() and cap is not None:
                cap.release()

    def load_image(self):
        file_path = filedialog.askopenfilename(
            title="選擇圖片",
            filetypes=[("圖片文件", "*.jpg *.jpeg *.png *.bmp *.gif")]
        )

        if file_path:
            self.image_path = file_path
            self.display_image(file_path)

    # edit
    # Replace the load_pdf_for_ocr method with this updated version
    def load_pdf_for_ocr(self):
        """載入 PDF 文件並轉換為圖像，但不自動進行 OCR"""
        file_path = filedialog.askopenfilename(
            title="選擇 PDF 文件",
            filetypes=[("PDF 文件", "*.pdf")]
        )

        if file_path:
            try:
                # 顯示正在處理的訊息
                self.text_box.delete("0.0", "end")
                self.text_box.insert("0.0", "正在處理 PDF 文件，請稍候...")
                self.root.update()

                # 使用 pdf2image 將 PDF 轉換為圖像
                from pdf2image import convert_from_path
                import os

                # 重要修改：正確處理 poppler 路徑
                if getattr(sys, 'frozen', False):
                    # 如果是打包後的環境，使用相對路徑
                    poppler_path = os.path.join(os.path.dirname(sys.executable), "poppler")
                    print(f"使用打包環境的 poppler 路徑: {poppler_path}")
                else:
                    # 開發環境使用原路徑
                    poppler_path = r'C:\Program Files\poppler-24.08.0\Library\bin'
                    print(f"使用開發環境的 poppler 路徑: {poppler_path}")

                # 確保 poppler 路徑存在
                if not os.path.exists(poppler_path):
                    print(f"警告: Poppler 路徑不存在: {poppler_path}")
                    # 嘗試添加到系統環境變量
                    os.environ["PATH"] = poppler_path + os.pathsep + os.environ["PATH"]
                    print(f"已將 Poppler 路徑添加到環境變量: {poppler_path}")

                # 嘗試轉換 PDF
                print(f"嘗試使用 poppler 路徑轉換 PDF: {poppler_path}")
                pages = convert_from_path(file_path, poppler_path=poppler_path)

                # 創建臨時圖像文件夾
                if not os.path.exists(self.temp_images_dir):
                    os.makedirs(self.temp_images_dir)

                # 儲存第一頁作為圖像預覽
                if pages:
                    # 儲存所有頁面
                    self.save_all_pdf_pages(pages)

                    # 設置當前頁面為第一頁
                    temp_img_path = os.path.join(self.temp_images_dir, f"pdf_page_0.jpg")

                    # 顯示第一頁圖像（這個函數也會處理按鈕的建立）
                    self.image_path = temp_img_path
                    self.display_image(temp_img_path)

                    # 清空文字框中的處理訊息
                    self.text_box.delete("0.0", "end")

                    # 顯示提示訊息
                    if len(pages) > 1:
                        self.text_box.insert("0.0",
                                             f"已載入 PDF 的第一頁 (共 {len(pages)} 頁)。\n請點擊「識別文字」按鈕使用 OCR 識別文字。")
                        messagebox.showinfo("PDF 載入成功",
                                            f"已載入 {len(pages)} 頁 PDF。\n目前顯示第一頁，您可點擊「選擇 PDF 頁面」按鈕切換頁面。")
                    else:
                        self.text_box.insert("0.0", "已載入 PDF。請點擊「識別文字」按鈕使用 OCR 識別文字。")
                        messagebox.showinfo("PDF 載入成功", "已載入單頁 PDF。")
                else:
                    messagebox.showwarning("警告", "無法從 PDF 提取頁面")

            except Exception as e:
                messagebox.showerror("錯誤", f"PDF 處理過程中發生錯誤: {str(e)}")
                print(f"PDF 處理錯誤詳情: {str(e)}")
                traceback.print_exc()

        # 將焦點設置回主窗口
        self.root.focus_force()

    def save_all_pdf_pages(self, pages):
        """儲存 PDF 的所有頁面為圖像文件"""
        try:
            for i, page in enumerate(pages):
                temp_img_path = os.path.join(self.temp_images_dir, f"pdf_page_{i}.jpg")
                page.save(temp_img_path, "JPEG")
                print(f"已儲存 PDF 第 {i + 1} 頁到: {temp_img_path}")

            # 儲存頁面信息，以便稍後使用
            self.pdf_page_count = len(pages)
            print(f"PDF 共有 {self.pdf_page_count} 頁")
        except Exception as e:
            print(f"儲存 PDF 頁面時出錯: {str(e)}")

    def select_pdf_page(self):
        """選擇要處理的 PDF 頁面"""
        if not hasattr(self, 'pdf_page_count') or self.pdf_page_count <= 1:
            messagebox.showinfo("提示", "當前 PDF 只有一頁或未載入多頁 PDF")
            return

        # 獲取當前頁面編號
        current_page = 0
        if self.image_path:
            # 從檔案名稱中提取頁面編號
            import re
            match = re.search(r'pdf_page_(\d+).jpg', self.image_path)
            if match:
                current_page = int(match.group(1))

        # 創建頁面選擇對話框
        page_select = ctk.CTkToplevel(self.root)
        page_select.title("選擇 PDF 頁面")
        page_select.geometry("300x200")
        page_select.resizable(False, False)

        # 設為模態對話框
        page_select.transient(self.root)
        page_select.grab_set()

        # 計算對話框置中位置
        window_x = self.root.winfo_rootx() + (self.root.winfo_width() // 2) - 150
        window_y = self.root.winfo_rooty() + (self.root.winfo_height() // 2) - 100
        page_select.geometry(f"+{window_x}+{window_y}")

        # 創建對話框內容
        frame = ctk.CTkFrame(page_select)
        frame.pack(fill="both", expand=True, padx=20, pady=20)

        # 提示標籤
        hint_label = ctk.CTkLabel(
            frame,
            text=f"選擇要處理的 PDF 頁面 (1-{self.pdf_page_count}):",
            font=("Arial", 14)
        )
        hint_label.pack(pady=10)

        # 頁面選擇 - 設置默認值為當前頁面
        page_var = ctk.StringVar(value=str(current_page + 1))  # 設為當前頁面
        page_values = [str(i + 1) for i in range(self.pdf_page_count)]

        page_dropdown = ctk.CTkOptionMenu(
            frame,
            variable=page_var,
            values=page_values,
            width=200
        )
        page_dropdown.pack(pady=10)

        # 確認按鈕
        def confirm_selection():
            try:
                page_num = int(page_var.get()) - 1  # 轉為0基索引
                if 0 <= page_num < self.pdf_page_count:
                    temp_img_path = os.path.join(self.temp_images_dir, f"pdf_page_{page_num}.jpg")
                    if os.path.exists(temp_img_path):
                        self.image_path = temp_img_path
                        self.display_image(temp_img_path)

                        # 更新頁碼標籤
                        if hasattr(self, 'page_info_label') and self.page_info_label.winfo_exists():
                            self.page_info_label.configure(text=f"第 {page_num + 1} 頁 / 共 {self.pdf_page_count} 頁")

                        page_select.destroy()
                    else:
                        messagebox.showerror("錯誤", f"找不到頁面圖像: {temp_img_path}")
                else:
                    messagebox.showerror("錯誤", f"頁碼必須在 1 到 {self.pdf_page_count} 之間")
            except ValueError:
                messagebox.showerror("錯誤", "請輸入有效的頁碼")

        confirm_btn = ctk.CTkButton(
            frame,
            text="確認",
            command=confirm_selection,
            width=120
        )
        confirm_btn.pack(pady=10)

        # 添加 Enter 鍵綁定
        page_select.bind("<Return>", lambda event: confirm_selection())

        # 讓視窗獲取焦點
        page_select.focus_force()

    def display_image(self, image_path):
        """載入並顯示圖片，添加查看大圖和選擇 PDF 頁面按鈕"""
        try:
            # 確認文件存在
            if not os.path.exists(image_path):
                print(f"顯示圖像失敗: 文件不存在 {image_path}")
                messagebox.showerror("錯誤", f"無法載入圖片: 文件不存在")
                return

            # 載入並顯示圖片
            image = Image.open(image_path)
            self.image_path = image_path

            # 檢查是否有多頁PDF
            has_multiple_pdf_pages = hasattr(self, 'pdf_page_count') and self.pdf_page_count > 1

            # 調整圖片大小以適應顯示區域
            display_width = 380
            # 根據是否有PDF頁面選擇按鈕調整高度
            display_height = 320 if has_multiple_pdf_pages else 350

            # 計算縮放比例
            width, height = image.size
            ratio = min(display_width / width, display_height / height)
            new_size = (int(width * ratio), int(height * ratio))

            # 重設圖片大小
            resized_image = image.resize(new_size, Image.Resampling.LANCZOS)

            # 使用 CTkImage 處理圖片
            ctk_image = ctk.CTkImage(light_image=resized_image, dark_image=resized_image, size=new_size)

            # 清除舊的圖片和框架
            if hasattr(self, 'image_label') and self.image_label:
                self.image_label.destroy()

            if hasattr(self, 'image_container') and self.image_container:
                self.image_container.destroy()

            # 創建整體容器框架
            self.image_container = ctk.CTkFrame(self.left_frame)
            self.image_container.pack(fill="both", expand=True, padx=10, pady=10)

            # 添加上方按鈕框架 - 只在有多頁PDF時顯示
            # 在容器中添加上方按鈕框架 - 只在有多頁PDF時顯示
            # 在容器中添加上方按鈕框架 - 只在有多頁PDF時顯示
            if has_multiple_pdf_pages:
                top_button_frame = ctk.CTkFrame(self.image_container, fg_color="transparent")
                top_button_frame.pack(fill="x", padx=10, pady=(0, 5))

                # 創建一個空白框架，以便按鈕組可以居中
                top_left_spacer = ctk.CTkFrame(top_button_frame, fg_color="transparent", width=10, height=1)
                top_left_spacer.pack(side="left", fill="x", expand=True)

                # 添加上一頁按鈕
                prev_page_btn = ctk.CTkButton(
                    top_button_frame,
                    text="◀",  # 左箭頭
                    command=lambda: self.navigate_pdf_page(-1),
                    width=30,
                    height=30,
                    fg_color="#9C27B0",
                    corner_radius=15  # 設置為圓形按鈕
                )
                prev_page_btn.pack(side="left", padx=5)

                # 添加選擇PDF頁面按鈕
                select_page_btn = ctk.CTkButton(
                    top_button_frame,
                    text="選擇PDF頁面",
                    command=self.select_pdf_page,
                    width=120,
                    fg_color="#9C27B0"
                )
                select_page_btn.pack(side="left", padx=5)

                # 添加下一頁按鈕
                next_page_btn = ctk.CTkButton(
                    top_button_frame,
                    text="▶",  # 右箭頭
                    command=lambda: self.navigate_pdf_page(1),
                    width=30,
                    height=30,
                    fg_color="#9C27B0",
                    corner_radius=15  # 設置為圓形按鈕
                )
                next_page_btn.pack(side="left", padx=5)

                # 再添加一個空白框架，完成居中效果
                top_right_spacer = ctk.CTkFrame(top_button_frame, fg_color="transparent", width=10, height=1)
                top_right_spacer.pack(side="left", fill="x", expand=True)

                # 獲取當前頁面編號
                current_page = 0
                if self.image_path:
                    # 從檔案名稱中提取頁面編號
                    import re
                    match = re.search(r'pdf_page_(\d+).jpg', self.image_path)
                    if match:
                        current_page = int(match.group(1))

                # 添加頁碼信息標籤
                page_info_frame = ctk.CTkFrame(self.image_container, fg_color="transparent")
                page_info_frame.pack(fill="x", padx=10, pady=(0, 5))

                # 創建頁碼標籤並居中
                page_info_label = ctk.CTkLabel(
                    page_info_frame,
                    text=f"第 {current_page + 1} 頁 / 共 {self.pdf_page_count} 頁",
                    font=("Arial", 12),
                    text_color=("#666666", "#AAAAAA")
                )
                page_info_label.pack(pady=(0, 5))

                # 儲存頁碼標籤的引用，以便在頁面切換時更新
                self.page_info_label = page_info_label

            # 在容器中創建圖片標籤
            self.image_label = ctk.CTkLabel(
                self.image_container,
                text="",
                image=ctk_image,
                fg_color=("#F3F3F3", "#333333"),
                corner_radius=8
            )
            self.image_label.pack(fill="both", expand=True, padx=0, pady=(0, 5))

            # 添加下方按鈕框架
            bottom_button_frame = ctk.CTkFrame(self.image_container, fg_color="transparent")
            bottom_button_frame.pack(fill="x", padx=10, pady=(0, 5))

            # 創建一個空白框架，以便按鈕可以居中
            bottom_left_spacer = ctk.CTkFrame(bottom_button_frame, fg_color="transparent", width=10, height=1)
            bottom_left_spacer.pack(side="left", fill="x", expand=True)

            # 添加查看大圖按鈕
            view_large_btn = ctk.CTkButton(
                bottom_button_frame,
                text="查看大圖",
                command=lambda: self.show_large_image(image_path),
                width=120,
                fg_color="#4a6cd1"
            )
            view_large_btn.pack(side="left", padx=5)

            # 再添加一個空白框架，完成居中效果
            bottom_right_spacer = ctk.CTkFrame(bottom_button_frame, fg_color="transparent", width=10, height=1)
            bottom_right_spacer.pack(side="left", fill="x", expand=True)

            # 保持對圖片的引用
            self.ctk_image = ctk_image

        except Exception as e:
            messagebox.showerror("錯誤", f"無法載入圖片: {str(e)}")
            print(f"顯示圖像錯誤詳情: {str(e)}")
            traceback.print_exc()

    def navigate_pdf_page(self, direction):
        """導航到上一頁或下一頁PDF

        參數:
            direction: 1表示下一頁，-1表示上一頁
        """
        if not hasattr(self, 'pdf_page_count') or self.pdf_page_count <= 1:
            return  # 如果沒有多頁PDF，不執行任何操作

        try:
            # 獲取當前頁面編號
            current_page = 0
            if self.image_path:
                # 從檔案名稱中提取頁面編號
                import re
                match = re.search(r'pdf_page_(\d+).jpg', self.image_path)
                if match:
                    current_page = int(match.group(1))

            # 計算新頁面
            new_page = (current_page + direction) % self.pdf_page_count  # 使用模運算實現循環效果

            # 構建新頁面的圖片路徑
            new_image_path = os.path.join(self.temp_images_dir, f"pdf_page_{new_page}.jpg")

            # 檢查文件是否存在
            if os.path.exists(new_image_path):
                # 更新圖片顯示
                self.image_path = new_image_path
                self.display_image(new_image_path)
                print(f"已導航到PDF第 {new_page + 1} 頁")

                # 如果頁碼標籤存在，更新其內容
                if hasattr(self, 'page_info_label') and self.page_info_label.winfo_exists():
                    self.page_info_label.configure(text=f"第 {new_page + 1} 頁 / 共 {self.pdf_page_count} 頁")
            else:
                print(f"找不到PDF頁面圖片: {new_image_path}")
                messagebox.showerror("錯誤", f"找不到頁面圖片: {new_image_path}")

        except Exception as e:
            print(f"導航PDF頁面時出錯: {str(e)}")
            traceback.print_exc()

    def show_large_image(self, image_path):
        """在單獨的視窗中顯示大圖"""
        try:
            # 檢查文件是否存在
            if not os.path.exists(image_path):
                messagebox.showerror("錯誤", "找不到圖片文件")
                return

            # 創建新視窗
            large_image_window = ctk.CTkToplevel(self.root)
            large_image_window.title("圖片查看器")

            # 設置視窗置頂
            large_image_window.attributes('-topmost', True)

            # 設置適當的大小
            screen_width = large_image_window.winfo_screenwidth()
            screen_height = large_image_window.winfo_screenheight()

            window_width = min(screen_width - 100, 1000)
            window_height = min(screen_height - 100, 800)

            # 居中顯示
            x_position = (screen_width - window_width) // 2
            y_position = (screen_height - window_height) // 2

            large_image_window.geometry(f"{window_width}x{window_height}+{x_position}+{y_position}")

            # 載入原始圖片
            original_image = Image.open(image_path)
            original_width, original_height = original_image.size

            # 計算適當的顯示大小
            display_width = window_width - 40
            display_height = window_height - 80

            ratio = min(display_width / original_width, display_height / original_height)
            display_size = (int(original_width * ratio), int(original_height * ratio))

            # 調整圖片大小
            display_image = original_image.resize(display_size, Image.Resampling.LANCZOS)

            # 創建tkinter兼容的圖片對象
            tk_image = ImageTk.PhotoImage(display_image)

            # 創建容器框架
            frame = ctk.CTkFrame(large_image_window)
            frame.pack(fill="both", expand=True, padx=20, pady=20)

            # 創建tkinter標籤來顯示圖片
            image_label = tk.Label(frame, image=tk_image,
                                   bg="#2b2b2b" if ctk.get_appearance_mode() == "Dark" else "#f0f0f0")
            image_label.image = tk_image  # 保持引用
            image_label.pack(fill="both", expand=True, padx=0, pady=0)

            # 添加關閉按鈕
            close_btn = ctk.CTkButton(
                frame,
                text="關閉",
                command=large_image_window.destroy,
                width=120
            )
            close_btn.pack(pady=10)

            # 讓視窗獲取焦點
            large_image_window.focus_force()

        except Exception as e:
            messagebox.showerror("錯誤", f"顯示大圖時出錯: {str(e)}")
            print(f"顯示大圖時出錯: {str(e)}")
            traceback.print_exc()

    def perform_ocr(self):
        if not self.image_path or not os.path.exists(self.image_path):
            messagebox.showwarning("警告", "請先載入有效的圖片或拍照")
            return

        try:
            # 顯示 OCR 選擇對話框
            ocr_choice = ctk.CTkToplevel(self.root)
            ocr_choice.title("選擇 OCR 方式")
            ocr_choice.geometry("350x200")
            ocr_choice.resizable(False, False)

            # 設為模態對話框
            ocr_choice.transient(self.root)
            ocr_choice.grab_set()

            # 計算對話框置中位置
            window_x = self.root.winfo_rootx() + (self.root.winfo_width() // 2) - 175
            window_y = self.root.winfo_rooty() + (self.root.winfo_height() // 2) - 100
            ocr_choice.geometry(f"+{window_x}+{window_y}")

            # 創建對話框內容
            frame = ctk.CTkFrame(ocr_choice)
            frame.pack(fill="both", expand=True, padx=20, pady=20)

            # 提示標籤
            hint_label = ctk.CTkLabel(
                frame,
                text="請選擇文字識別方式:",
                font=("Arial", 14, "bold")
            )
            hint_label.pack(pady=10)

            # 使用本地 OCR
            def use_local_ocr():
                ocr_choice.destroy()
                # 使用本地 Tesseract 進行 OCR
                self.text_content = pytesseract.image_to_string(
                    Image.open(self.image_path),
                    lang='chi_sim+chi_tra'
                )

                self.text_content = self.clean_ocr_text(self.text_content)

                # 然後再顯示到文字框
                self.text_box.delete("0.0", "end")
                self.text_box.insert("0.0", self.text_content)

                # 將滾動位置設置到頂部
                self.text_box.see("1.0")

                # 讓文字框獲得焦點
                self.text_box.focus_set()

            # 使用在線 OCR
            def use_online_ocr():
                ocr_choice.destroy()
                # 使用 OCR.space 在線服務
                self.text_content = self.perform_ocr_online(self.image_path)

                self.text_content = self.clean_ocr_text(self.text_content)

                # 然後再顯示到文字框
                self.text_box.delete("0.0", "end")
                self.text_box.insert("0.0", self.text_content)

                # 將滾動位置設置到頂部
                self.text_box.see("1.0")

                # 讓文字框獲得焦點
                self.text_box.focus_set()

            # 按鈕框架
            btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
            btn_frame.pack(pady=15)

            # 本地 OCR 按鈕
            local_btn = ctk.CTkButton(
                btn_frame,
                text="本地 OCR",
                command=use_local_ocr,
                width=120,
                fg_color="#4CAF50",
                hover_color="#3d8b40"
            )
            local_btn.pack(side="left", padx=10)

            # 在線 OCR 按鈕
            online_btn = ctk.CTkButton(
                btn_frame,
                text="在線 OCR",
                command=use_online_ocr,
                width=120,
                fg_color="#2196F3",
                hover_color="#1976D2"
            )
            online_btn.pack(side="left", padx=10)

            # 添加備註說明
            note_label = ctk.CTkLabel(
                frame,
                text="提示: 在線 OCR 通常識別效果更好，Size不多於1MB",
                font=("Arial", 12),
                text_color=("#666666", "#AAAAAA")
            )
            note_label.pack(pady=10)

            # 添加 Enter 鍵綁定到整個視窗，預設使用本地 OCR
            ocr_choice.bind("<Return>", lambda event: use_local_ocr())

            # 讓視窗獲取焦點
            ocr_choice.focus_force()

        except Exception as e:
            messagebox.showerror("錯誤", f"OCR過程中發生錯誤: {str(e)}")
            print(f"OCR錯誤詳情: {str(e)}")

    def load_text_with_numbers(self, file_path):
        """從檔案載入文字並添加編號"""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                loaded_text = f.read()

            # 將文字設置到文字框
            self.text_box.delete("0.0", "end")
            self.text_box.insert("0.0", loaded_text)
            self.text_content = loaded_text

            return True
        except Exception as e:
            print(f"載入文字時出錯: {str(e)}")
            return False

    # 添加一個切換編號顯示的按鈕功能
    def toggle_sentence_numbers(self):
        """切換句子編號的顯示狀態"""
        if not hasattr(self, 'showing_numbers'):
            self.showing_numbers = False

        if self.showing_numbers:
            self.remove_sentence_numbers()
            self.showing_numbers = False
            if hasattr(self, 'toggle_numbers_btn'):
                self.toggle_numbers_btn.configure(text="顯示句子編號")
        else:
            self.add_sentence_numbers()
            self.showing_numbers = True
            if hasattr(self, 'toggle_numbers_btn'):
                self.toggle_numbers_btn.configure(text="隱藏句子編號")

    def start_speaking(self):
        """開始朗讀文本 - 改進的執行緒管理版本"""
        try:
            text_to_speak = self.text_box.get("0.0", "end").strip()
            if not text_to_speak:
                messagebox.showwarning("警告", "沒有文字可以朗讀")
                return

            # 如果已經在朗讀，先停止
            if self.is_speaking:
                self.stop_speaking()
                # 等待確保停止完成
                time.sleep(0.5)

            # 設置正在朗讀狀態
            self.is_speaking = True

            # 禁用朗讀按鈕，避免多次點擊
            self.btn_play.configure(state="disabled", text="朗讀中...")
            self.btn_stop.configure(fg_color="#FF0000")  # 使停止按鈕更明顯

            # 獲取語速
            speed = self.speed_scale.get() / 100.0

            # 清理任何已完成但未移除的執行緒
            self.clean_finished_threads()

            # 在單獨的線程中執行朗讀，避免阻塞主線程
            self.speech_thread = threading.Thread(
                target=self.speak_text_with_speed_threaded,
                args=(text_to_speak, speed)
            )
            self.speech_thread.daemon = True  # 設置為守護線程，確保主程序結束時線程也會結束

            # 追蹤這個執行緒
            self.active_threads.append(self.speech_thread)

            # 啟動執行緒
            self.speech_thread.start()

            # 啟動監控線程狀態的計時器
            self.root.after(100, self.check_speech_thread)

        except Exception as e:
            print(f"開始朗讀時出錯: {str(e)}")
            traceback.print_exc()
            self.is_speaking = False
            self.btn_play.configure(state="normal", text="開始朗讀")
            self.btn_stop.configure(fg_color="#F44336")  # 恢復原來的顏色

    def check_speech_thread(self):
        """檢查朗讀線程狀態"""
        try:
            if hasattr(self, 'speech_thread') and self.speech_thread:
                if not self.speech_thread.is_alive() or not self.is_speaking:
                    # 線程已結束或停止標誌被設置
                    self.btn_play.configure(state="normal", text="開始朗讀")
                    self.btn_stop.configure(fg_color="#F44336")  # 恢復原來的顏色
                    self.is_speaking = False
                else:
                    # 線程仍在運行，繼續檢查
                    self.root.after(100, self.check_speech_thread)
        except Exception as e:
            print(f"檢查朗讀線程時出錯: {str(e)}")

    def clean_finished_threads(self):
        """清理已完成的執行緒"""
        try:
            active = []
            for thread in self.active_threads:
                if thread.is_alive():
                    active.append(thread)
                else:
                    print(f"清理已完成的執行緒: {thread.name}")

            # 更新活動執行緒列表
            self.active_threads = active
        except Exception as e:
            print(f"清理執行緒時出錯 (忽略): {str(e)}")

    # 修改 speak_text_with_speed_threaded 方法
    def speak_text_with_speed_threaded(self, text, speed_value):
        """線程安全版本的朗讀函數 - 【修復版】改善 lock 使用避免死鎖"""
        thread_id = threading.get_ident()
        try:
            print(f"執行緒 {thread_id} 開始朗讀")

            # 【修復】只在獲取設置時使用 lock，不要在整個朗讀過程中持有 lock
            # 這樣可以避免死鎖
            language = None
            voice_id = None
            processed_text = text

            # 使用 lock 只保護設置讀取
            lock_acquired = self.speech_lock.acquire(timeout=2.0)  # 設置超時避免永久等待
            if not lock_acquired:
                print(f"執行緒 {thread_id} 無法獲取 lock，跳過此次朗讀")
                return

            try:
                # 檢查是否仍處於朗讀狀態
                if not self.is_speaking:
                    print(f"執行緒 {thread_id} 檢測到停止標記，結束朗讀")
                    return

                # 獲取語言和語音引擎類型
                language = self.language_var.get()

                if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                    voice_id = self.mandarin_voice_var.get()
                elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                    voice_id = self.cantonese_voice_var.get()
                elif language == "en" and hasattr(self, 'english_voice_var'):
                    voice_id = self.english_voice_var.get()

                # 檢查是否使用gTTS
                engine_type = "gtts" if voice_id and voice_id.startswith("gtts_") else "pyttsx3"

                # 處理文本，處理標點符號
                if hasattr(self, 'read_punctuation') and self.read_punctuation.get():
                    print(f"處理標點符號 - 語言: {language}, 引擎: {engine_type}")
                    processed_text = self.clean_punctuation_for_dictation(text, engine_type)
                else:
                    processed_text = text
            finally:
                # 【修復】立即釋放 lock，不要在朗讀期間持有
                self.speech_lock.release()

            # 在 lock 外進行實際朗讀，這樣不會阻塞其他操作
            if self.is_speaking:
                success = self.speak_with_stability(processed_text, speed_value)
                print(f"執行緒 {thread_id} 完成朗讀, 結果: {'成功' if success else '失敗'}")

        except Exception as e:
            print(f"執行緒 {thread_id} 朗讀時出錯: {str(e)}")
            traceback.print_exc()
        finally:
            # 確保狀態被重置
            self.is_speaking = False
            print(f"執行緒 {thread_id} 結束")

            # 從活動執行緒列表中移除
            try:
                current = threading.current_thread()
                if current in self.active_threads:
                    self.active_threads.remove(current)
            except Exception as e:
                print(f"從執行緒列表移除時出錯 (忽略): {str(e)}")

    def speak_with_stability(self, text, speed_value):
        """更穩定的朗讀實現，支持強制中止"""
        try:
            # 獲取當前選擇的語言
            language = self.language_var.get()

            # 定義最大文本長度
            MAX_TEXT_LENGTH = 500  # 每段最多500個字符

            # 如果文本過長，拆分成多個段落
            if len(text) > MAX_TEXT_LENGTH:
                print(f"文本過長 ({len(text)}字符)，拆分為多個段落進行朗讀")
                segments = []

                # 嘗試按句子拆分
                current_segment = ""
                sentence_endings = ['.', '。', '!', '！', '?', '？', ';', '；']

                for char in text:
                    current_segment += char

                    # 檢查是否到達段落邊界
                    if len(current_segment) >= MAX_TEXT_LENGTH:
                        # 尋找最後一個句子結束標記
                        last_end = -1
                        for end in sentence_endings:
                            pos = current_segment.rfind(end)
                            if pos > last_end:
                                last_end = pos

                        if last_end > 0:
                            # 在句子結束處分段
                            segments.append(current_segment[:last_end + 1])
                            current_segment = current_segment[last_end + 1:]
                        else:
                            # 如果找不到句子結束，在最後一個空格處分段
                            last_space = current_segment.rfind(' ')
                            if last_space > 0:
                                segments.append(current_segment[:last_space])
                                current_segment = current_segment[last_space:]
                            else:
                                # 沒有適合的分段點，直接分段
                                segments.append(current_segment)
                                current_segment = ""

                # 添加最後一個段落
                if current_segment:
                    segments.append(current_segment)

                print(f"文本被拆分為 {len(segments)} 個段落")

                # 逐段朗讀
                for i, segment in enumerate(segments):
                    if not self.is_speaking:
                        print("朗讀被中止")
                        break

                    print(f"朗讀第 {i + 1}/{len(segments)} 段 ({len(segment)} 字符)")
                    self.speak_single_segment(segment, language, speed_value)
            else:
                # 文本不長，直接朗讀
                self.speak_single_segment(text, language, speed_value)

        except Exception as e:
            print(f"穩定朗讀時出錯: {str(e)}")
            traceback.print_exc()

    def initialize_engine(self):
        """初始化語音引擎 - 【修復版】確保引擎可用"""
        try:
            # 【修復】對於 pyttsx3，最安全的做法是每次都創建新引擎
            # 因為 runAndWait() 後引擎可能處於不穩定狀態
            if hasattr(self, 'engine') and self.engine is not None:
                try:
                    self.engine.stop()
                except:
                    pass

            # 創建新引擎
            self.engine = pyttsx3.init()
            print("語音引擎已初始化")
            return True
        except Exception as e:
            print(f"初始化語音引擎時出錯: {str(e)}")
            traceback.print_exc()
            return False

    def speak_single_segment(self, text, language, speed_value):
        """朗讀單個文本段落 - 【修復版】確保每次都重新創建引擎"""
        try:
            # 檢查是否仍處於朗讀狀態
            if not self.is_speaking:
                return

            # 獲取對應語言的語音ID
            voice_id = None
            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                voice_id = self.mandarin_voice_var.get()
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                voice_id = self.cantonese_voice_var.get()
            elif language == "en" and hasattr(self, 'english_voice_var'):
                voice_id = self.english_voice_var.get()

            # 檢查是否選擇了在線語音選項
            if voice_id and voice_id.startswith("gtts_"):
                print("使用gTTS在線語音")
                self.use_gtts(text, language)
                return

            # 檢查是否找到了語音ID
            if not voice_id:
                print("未找到合適的語音ID，使用gTTS")
                self.use_gtts(text, language)
                return

            # 【修復】每次朗讀前強制重新創建引擎，確保 Tracy/Tammy 等語音正常工作
            try:
                if hasattr(self, 'engine') and self.engine:
                    try:
                        self.engine.stop()
                    except:
                        pass
                self.engine = pyttsx3.init()
                print("已重新創建語音引擎")
            except Exception as e:
                print(f"創建引擎失敗: {str(e)}，嘗試使用gTTS替代")
                self.use_gtts(text, language)
                return

            # 設置語音和語速
            self.engine.setProperty('voice', voice_id)
            voice_name = self.all_voices.get(voice_id, {}).get("name", "未知語音")
            print(f"使用語音: {voice_name} (ID: {voice_id})")

            # 設置語速
            self.engine.setProperty('rate', int(150 * speed_value))

            # 【修復】移除了重複的 connect 調用，這會導致回調累積

            # 特殊處理Tracy語音 - 只用於廣東話
            if "tracy" in voice_name.lower() and language != "zh-HK":
                print(f"警告：Tracy語音只適合廣東話，當前語言為{language}")
                if language == "zh-CN":
                    print("自動切換到gTTS普通話...")
                    self.use_gtts(text, language)
                    return

            # 使用runAndWait方式朗讀文本
            try:
                self.engine.say(text)
                self.engine.runAndWait()
                print("引擎朗讀完成")
                return True
            except Exception as e:
                print(f"引擎朗讀時出錯: {str(e)}")
                traceback.print_exc()

                # 嘗試使用gTTS
                if self.is_speaking:
                    try:
                        print("嘗試使用gTTS作為備用...")
                        self.use_gtts(text, language)
                        return True
                    except Exception as fallback_e:
                        print(f"gTTS備用也失敗: {str(fallback_e)}")

                return False

        except Exception as e:
            print(f"單段朗讀時出錯: {str(e)}")
            traceback.print_exc()
            return False

    def test_selected_voice(self):
        """測試當前選擇的語音"""
        try:
            language = self.language_var.get()

            # 獲取所選語音的信息
            selected_voice_name = self.voice_dropdown.get()
            selected_voice = None

            # 查找選擇的語音
            for voice in self.voice_categories.get(language, []):
                if voice["display_name"] == selected_voice_name:
                    selected_voice = voice
                    break

            if not selected_voice:
                messagebox.showwarning("警告", "請先選擇一個語音")
                return

            voice_id = selected_voice["id"]
            voice_name = selected_voice["name"]

            # 檢查是否選擇了在線語音
            if voice_id.startswith("gtts_"):
                # 根據語言選擇測試文本
                if language == "zh-CN":
                    test_text = "這是普通話語音測試"
                elif language == "zh-HK":
                    test_text = "這是廣東話語音測試"
                else:  # 英文
                    test_text = "This is an English voice test"

                # 移除這個訊息框，直接測試
                # messagebox.showinfo("在線語音測試", f"正在使用 gTTS 測試 {language} 語音...")
                print(f"正在使用 gTTS 測試 {language} 語音...")

                # 直接使用 gTTS 進行測試
                self.use_gtts(test_text, language)
                return

            # 設置語音
            self.engine.setProperty('voice', voice_id)

            # 特殊處理Tracy語音
            if "tracy" in voice_name.lower():
                # Tracy只適合廣東話
                if language != "zh-HK":
                    messagebox.showwarning("語音不匹配", "Tracy語音只適合廣東話，將使用廣東話進行測試")
                    test_text = "這是廣東話語音測試"
                else:
                    test_text = "這是廣東話語音測試"
            else:
                # 根據語言選擇測試文本
                if language == "zh-CN":
                    test_text = "這是普通話語音測試"
                elif language == "zh-HK":
                    test_text = "這是廣東話語音測試"
                else:  # 英文
                    test_text = "This is an English voice test"

            # 朗讀測試文本
            print(f"測試語音: {voice_name} (ID: {voice_id}), 文本: {test_text}")
            self.engine.say(test_text)
            self.engine.runAndWait()

            print(f"語音測試成功: {voice_name}")

        except Exception as e:
            print(f"測試語音時出錯: {str(e)}")
            traceback.print_exc()

            # 嘗試使用gTTS測試
            try:
                # 同樣移除這個訊息框
                # messagebox.showinfo("本地語音失敗", "本地語音測試失敗，嘗試使用gTTS進行測試...")
                print("本地語音測試失敗，嘗試使用gTTS進行測試...")

                # 根據語言選擇測試文本
                if language == "zh-CN":
                    test_text = "這是普通話語音測試"
                elif language == "zh-HK":
                    test_text = "這是廣東話語音測試"
                else:  # 英文
                    test_text = "This is an English voice test"

                # 使用gTTS測試
                self.use_gtts(test_text, language)

            except Exception as gtts_e:
                print(f"gTTS測試也失敗: {str(gtts_e)}")
                messagebox.showerror("測試失敗", "所有語音測試方法都失敗了")

    # def process_punctuation(self, text):
    #     """處理文本中的標點符號，添加停頓後再朗讀標點符號名稱"""
    #     # 中文標點符號名稱
    #     chinese_punctuation_names = {
    #         ',': '逗號',
    #         '.': '句號',
    #         '?': '問號',
    #         '!': '感嘆號',
    #         ';': '分號',
    #         ':': '冒號',
    #         '"': '雙引號',
    #         "'": '單引號',
    #         '(': '左括號',
    #         ')': '右括號',
    #         '[': '左方括號',
    #         ']': '右方括號',
    #         '{': '左大括號',
    #         '}': '右大括號',
    #         '<': '小於號',
    #         '>': '大於號',
    #         '-': '連接號',
    #         '_': '下劃線',
    #         '+': '加號',
    #         '=': '等於號',
    #         '/': '斜線',
    #         '\\': '反斜線',
    #         '*': '星號',
    #         '#': '井號',
    #         '@': '艾特',
    #         '&': '和號',
    #         '%': '百分號',
    #         '^': '插入符號',
    #         '~': '波浪號',
    #         '|': '豎線',
    #         '。': '句號',
    #         '，': '逗號',
    #         '、': '頓號',
    #         '；': '分號',
    #         '：': '冒號',
    #         '？': '問號',
    #         '！': '驚嘆號',
    #         # ... 其他中文標點
    #     }
    #
    #     # 英文標點符號名稱
    #     english_punctuation_names = {
    #         ',': 'comma',
    #         '.': 'fullstop',
    #         '?': 'question mark',
    #         '!': 'exclamation mark',
    #         ';': 'semicolon',
    #         ':': 'colon',
    #         '"': 'quotation mark',
    #         "'": 'apostrophe',
    #         '(': 'left parenthesis',
    #         ')': 'right parenthesis',
    #         '[': 'left bracket',
    #         ']': 'right bracket',
    #         '{': 'left brace',
    #         '}': 'right brace',
    #         '<': 'less than',
    #         '>': 'greater than',
    #         '-': 'hyphen',
    #         '_': 'underscore',
    #         '+': 'plus',
    #         '=': 'equals',
    #         '/': 'slash',
    #         '\\': 'backslash',
    #         '*': 'asterisk',
    #         '#': 'hash',
    #         '@': 'at sign',
    #         '&': 'ampersand',
    #         '%': 'percent',
    #         '^': 'caret',
    #         '~': 'tilde',
    #         '|': 'vertical bar'
    #     }
    #
    #     # 判断文本是否主要是英文
    #     is_english_text = sum(1 for c in text if ord(c) < 128 and c.isalpha()) > sum(1 for c in text if ord(c) >= 128)
    #
    #     # 根据文本类型选择标点符号朗读方式
    #     punctuation_names = english_punctuation_names if is_english_text else chinese_punctuation_names
    #
    #     # 處理文本 - 新方法：添加停頓
    #     result = ""
    #     for i, char in enumerate(text):
    #         # 處理標點符號
    #         if char in punctuation_names:
    #             # 檢查是否需要停頓（前面不是空白且不是標點）
    #             if i > 0 and not text[i - 1].isspace() and text[i - 1] not in punctuation_names:
    #                 # 添加停頓，SSML <break> 標籤會被pyttsx3忽略，但不影響朗讀
    #                 # 這裡使用逗號作為自然停頓
    #                 result += ", "
    #
    #             # 添加標點符號名稱，前後加空格以便更清晰地分隔
    #             result += f" {punctuation_names[char]} "
    #         else:
    #             result += char
    #
    #     return result
    #
    # def process_punctuation_enhanced(self, text, engine_type="pyttsx3"):
    #     """增強版的標點符號處理，支持不同語音引擎的停頓控制"""
    #     # 中文標點符號名稱
    #     chinese_punctuation_names = {
    #         ',': '逗號',
    #         '.': '句號',
    #         '?': '問號',
    #         '!': '感嘆號',
    #         ';': '分號',
    #         ':': '冒號',
    #         '"': '雙引號',
    #         "'": '單引號',
    #         '(': '左括號',
    #         ')': '右括號',
    #         '[': '左方括號',
    #         ']': '右方括號',
    #         '{': '左大括號',
    #         '}': '右大括號',
    #         '<': '小於號',
    #         '>': '大於號',
    #         '-': '連接號',
    #         '_': '下劃線',
    #         '+': '加號',
    #         '=': '等於號',
    #         '/': '斜線',
    #         '\\': '反斜線',
    #         '*': '星號',
    #         '#': '井號',
    #         '@': '艾特',
    #         '&': '和號',
    #         '%': '百分號',
    #         '^': '插入符號',
    #         '~': '波浪號',
    #         '|': '豎線',
    #         '。': '句號',
    #         '，': '逗號',
    #         '、': '頓號',
    #         '；': '分號',
    #         '：': '冒號',
    #         '？': '問號',
    #         '！': '驚嘆號',
    #         # ... 其他中文標點
    #     }
    #
    #     # 英文標點符號名稱
    #     english_punctuation_names = {
    #         ',': 'comma',
    #         '.': 'fullstop',
    #         '?': 'question mark',
    #         '!': 'exclamation mark',
    #         ';': 'semicolon',
    #         ':': 'colon',
    #         '"': 'quotation mark',
    #         "'": 'apostrophe',
    #         '(': 'left parenthesis',
    #         ')': 'right parenthesis',
    #         '[': 'left bracket',
    #         ']': 'right bracket',
    #         '{': 'left brace',
    #         '}': 'right brace',
    #         '<': 'less than',
    #         '>': 'greater than',
    #         '-': 'hyphen',
    #         '_': 'underscore',
    #         '+': 'plus',
    #         '=': 'equals',
    #         '/': 'slash',
    #         '\\': 'backslash',
    #         '*': 'asterisk',
    #         '#': 'hash',
    #         '@': 'at sign',
    #         '&': 'ampersand',
    #         '%': 'percent',
    #         '^': 'caret',
    #         '~': 'tilde',
    #         '|': 'vertical bar'
    #     }
    #
    #     # 判断文本是否主要是英文
    #     is_english_text = sum(1 for c in text if ord(c) < 128 and c.isalpha()) > sum(1 for c in text if ord(c) >= 128)
    #
    #     # 根据文本类型选择标点符号朗读方式
    #     punctuation_names = english_punctuation_names if is_english_text else chinese_punctuation_names
    #
    #     # 句子結束標點符號列表
    #     sentence_endings = ['.', '。', '!', '！', '?', '？']
    #
    #     # 根據語音引擎類型選擇不同的停頓方法
    #     if engine_type == "gtts":
    #         # gTTS處理：添加逗號作為自然停頓
    #         result = ""
    #         for i, char in enumerate(text):
    #             if char in punctuation_names:
    #                 # 檢查是否需要停頓（前面不是空白且不是標點）
    #                 if i > 0 and not text[i - 1].isspace() and text[i - 1] not in punctuation_names:
    #                     # 在標點符號前添加停頓
    #                     result += ", , ,"
    #
    #                 # 添加標點符號名稱
    #                 result += f" {punctuation_names[char]} "
    #
    #                 # 在標點符號後添加停頓，尤其是句子結束標點
    #                 if char in sentence_endings:
    #                     result += ", , ,"  # 句子結束標點使用更長的停頓
    #                 else:
    #                     result += ", , ,"  # 一般標點使用一般停頓
    #             else:
    #                 result += char
    #     else:
    #         # pyttsx3處理：添加停頓和語氣變化
    #         result = ""
    #         for i, char in enumerate(text):
    #             if char in punctuation_names:
    #                 # 檢查是否需要停頓（前面不是空白且不是標點）
    #                 if i > 0 and not text[i - 1].isspace() and text[i - 1] not in punctuation_names:
    #                     # 在標點符號前添加停頓
    #                     result += ", , ,"  # 使用多個逗號來強調停頓
    #
    #                 # 添加標點符號名稱
    #                 result += f" {punctuation_names[char]} "
    #
    #                 # 在標點符號後添加停頓，尤其是句子結束標點
    #                 if char in sentence_endings:
    #                     result += ", , , "  # 句子結束標點使用更長的停頓
    #                 else:
    #                     result += ", , , "  # 一般標點使用一般停頓
    #             else:
    #                 result += char
    #
    #     return result

    def speak_text_with_speed(self, text, speed_value):
        """根據選擇的語言和語音進行朗讀，支持標點符號處理的改進版本"""
        try:
            # 處理文本，處理標點符號
            if hasattr(self, 'read_punctuation') and self.read_punctuation.get():
                # 獲取語音引擎類型
                voice_id = None
                language = self.language_var.get()

                if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                    voice_id = self.mandarin_voice_var.get()
                elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                    voice_id = self.cantonese_voice_var.get()
                elif language == "en" and hasattr(self, 'english_voice_var'):
                    voice_id = self.english_voice_var.get()

                # 檢查是否使用gTTS
                engine_type = "gtts" if voice_id and voice_id.startswith("gtts_") else "pyttsx3"

                # 使用增強版本的標點符號處理
                processed_text = self.clean_punctuation_for_dictation(text, engine_type)
            else:
                processed_text = text

            # 獲取當前選擇的語言
            language = self.language_var.get()

            print(f"處理後的文本: {processed_text}，語速: {speed_value}, 語言: {language}")

            # 獲取對應語言的語音ID
            voice_id = None
            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                voice_id = self.mandarin_voice_var.get()
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                voice_id = self.cantonese_voice_var.get()
            elif language == "en" and hasattr(self, 'english_voice_var'):
                voice_id = self.english_voice_var.get()

            # 檢查是否選擇了在線語音選項
            if voice_id and voice_id.startswith("gtts_"):
                print("選擇了gTTS在線語音選項")
                self.use_gtts(processed_text, language)
                return

            # 檢查是否找到了語音ID
            if not voice_id:
                print("未找到合適的語音ID，嘗試使用gTTS")
                self.use_gtts(processed_text, language)
                return

            # 設置語音和語速
            self.engine.setProperty('voice', voice_id)
            voice_name = self.all_voices.get(voice_id, {}).get("name", "未知語音")
            print(f"使用語音: {voice_name} (ID: {voice_id})")

            # 設置語速
            self.engine.setProperty('rate', int(150 * speed_value))

            # 特殊處理Tracy語音 - 只用於廣東話
            if "tracy" in voice_name.lower() and language != "zh-HK":
                print(f"警告：Tracy語音只適合廣東話，當前語言為{language}")
                if language == "zh-CN":
                    print("自動切換到gTTS普通話...")
                    self.use_gtts(processed_text, language)
                    return

            # 直接朗讀文本
            self.engine.say(processed_text)
            print("朗讀文本中...")
            self.engine.runAndWait()
            print("成功使用語音引擎朗讀文本")

        except Exception as e:
            print(f"語音引擎錯誤: {str(e)}")
            traceback.print_exc()

            # 嘗試使用gTTS
            try:
                print("嘗試使用gTTS作為備用...")
                self.use_gtts(processed_text, language)
            except Exception as fallback_e:
                print(f"gTTS備用也失敗: {str(fallback_e)}")

    def use_gtts(self, text, language):
        """使用gTTS在線語音服務，支持標點符號處理並添加空文本檢查"""
        try:
            # 檢查文本是否為空或僅包含標點符號
            stripped_text = text.strip()

            # 定義標點符號列表，正確處理#符號
            punctuation_chars = ".,;:!?()[]{}\"\"\''-+*/\\<>=@#$%^&_|~`"

            # 檢查是否為空或僅包含標點符號
            only_punctuation = True
            if stripped_text:  # 如果不是空字符串才檢查
                for c in stripped_text:
                    if c not in punctuation_chars and not c.isspace():
                        only_punctuation = False
                        break

            if not stripped_text or only_punctuation:
                print(f"警告: 文本為空或僅包含標點符號: '{text}'，跳過語音生成")
                return True  # 返回成功，但實際不生成語音

            # 轉換語言代碼
            tts_lang = "en"
            if language == "zh-CN":
                tts_lang = "zh-CN"  # 普通話
            elif language == "zh-HK":
                tts_lang = "yue"  # 廣東話

            # 獲取當前選擇的語音ID
            voice_id = None
            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                voice_id = self.mandarin_voice_var.get()
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                voice_id = self.cantonese_voice_var.get()
            elif language == "en" and hasattr(self, 'english_voice_var'):
                voice_id = self.english_voice_var.get()

            # 生成臨時音頻文件
            timestamp = int(time.time())
            temp_mp3 = os.path.join(self.temp_audio_dir, f"gtts_{timestamp}.mp3")

            # 使用gTTS生成語音
            print(f"使用gTTS生成{tts_lang}語音... (語音ID: {voice_id})")
            tts = gTTS(text=text, lang=tts_lang)
            tts.save(temp_mp3)

            # 檢查文件是否生成成功
            if os.path.exists(temp_mp3) and os.path.getsize(temp_mp3) > 0:
                print(f"成功生成gTTS語音文件: {temp_mp3}")

                # 播放音頻
                self.play_audio_file(temp_mp3)
                return True
            else:
                raise Exception("語音文件生成失敗")

        except Exception as e:
            print(f"gTTS語音生成失敗: {str(e)}")
            traceback.print_exc()
            messagebox.showerror("語音失敗", f"無法使用gTTS朗讀文本: {str(e)}")
            return False

    def play_audio_file(self, audio_file):
        """播放音頻文件"""
        try:
            # 檢查文件是否存在
            if not os.path.exists(audio_file):
                print(f"文件不存在: {audio_file}")
                return False

            if os.path.getsize(audio_file) == 0:
                print(f"文件為空: {audio_file}")
                return False

            print(f"播放音頻文件: {audio_file}")

            # 確保pygame已初始化
            if not pygame.mixer.get_init():
                pygame.mixer.init()
                print("初始化pygame混音器")

            # 嘗試播放音頻
            pygame.mixer.music.load(audio_file)
            pygame.mixer.music.play()

            # 等待播放完成
            while pygame.mixer.music.get_busy():
                pygame.time.Clock().tick(10)
                try:
                    # 更新UI
                    self.root.update()
                except Exception as e:
                    print(f"更新UI出錯 (忽略): {str(e)}")
                    break

            return True

        except Exception as e:
            print(f"播放音頻出錯: {str(e)}")
            traceback.print_exc()
            return False

    def use_edge_tts_by_name(self, text, voice_name, output_file):
        """通過指定語音名稱使用Edge TTS"""
        try:
            # 創建一個新的事件循環
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            # 運行語音生成任務
            success = loop.run_until_complete(self.edge_tts.generate_speech(text, voice_name, output_file))

            # 關閉事件循環
            loop.close()

            return success
        except Exception as e:
            print(f"使用Edge TTS (按名稱) 時出錯: {str(e)}")
            return False

    async def edge_tts_speak(self, text, locale, output_file):
        """使用Edge TTS生成語音"""
        try:
            # 選擇合適的語音
            voice_name = self.edge_tts.get_voice_for_locale(locale)
            print(f"使用Edge TTS語音: {voice_name}")

            # 生成語音
            success = await self.edge_tts.generate_speech(text, voice_name, output_file)

            if success:
                print(f"Edge TTS成功生成語音: {output_file}")
                return True
            else:
                print(f"Edge TTS無法生成語音")
                return False
        except Exception as e:
            print(f"Edge TTS生成語音時出錯: {str(e)}")
            return False

    def use_edge_tts(self, text, locale, output_file):
        """通過創建事件循環使用Edge TTS"""
        try:
            # 創建一個新的事件循環
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            # 運行語音生成任務
            success = loop.run_until_complete(self.edge_tts_speak(text, locale, output_file))

            # 關閉事件循環
            loop.close()

            return success
        except Exception as e:
            print(f"使用Edge TTS時出錯: {str(e)}")
            return False

    def get_locale_for_language(self, language):
        """根據語言代碼返回對應的Edge TTS語言區域設置"""
        locale_map = {
            "zh-CN": "zh-CN",  # 普通話
            "zh-HK": "zh-HK",  # 廣東話
            "zh-TW": "zh-TW",  # 台灣腔
            "en": "en-US"  # 英文
        }
        return locale_map.get(language, "en-US")  # 默認返回美式英語

    def play_audio(self, audio_file):
        """播放音頻文件"""
        try:
            # 確認文件存在
            if not os.path.exists(audio_file):
                print(f"播放失敗: 文件不存在 {audio_file}")
                self.is_speaking = False
                if not hasattr(self, 'dictation_window') or not self.dictation_window.winfo_exists():
                    messagebox.showerror("錯誤", "音頻文件不存在")
                return

            file_size = os.path.getsize(audio_file)
            if file_size == 0:
                print(f"播放失敗: 文件為空 {audio_file}")
                self.is_speaking = False
                if not hasattr(self, 'dictation_window') or not self.dictation_window.winfo_exists():
                    messagebox.showerror("錯誤", "音頻文件為空")
                return

            print(f"正在播放音頻: {audio_file} (大小: {file_size} 字節)")

            # 確保pygame mixer已初始化
            if not pygame.mixer.get_init():
                pygame.mixer.init()
                print("重新初始化pygame mixer")

            # 為避免文件鎖定問題，複製一份音頻文件
            temp_play_file = os.path.join(self.temp_audio_dir, f"play_copy_{int(time.time())}.mp3")
            try:
                # 複製文件以避免鎖定問題
                with open(audio_file, 'rb') as src_file:
                    file_content = src_file.read()

                with open(temp_play_file, 'wb') as dst_file:
                    dst_file.write(file_content)

                print(f"已創建播放用臨時文件: {temp_play_file}")

                # 使用 pygame 播放 mp3
                try:
                    pygame.mixer.music.load(temp_play_file)
                    pygame.mixer.music.play()
                except Exception as load_error:
                    print(f"載入音頻文件時出錯: {str(load_error)}")
                    # 嘗試直接使用原始文件
                    pygame.mixer.music.load(audio_file)
                    pygame.mixer.music.play()
                    print("使用原始文件播放成功")

                # 等待播放完成
                while pygame.mixer.music.get_busy():
                    pygame.time.Clock().tick(10)
                    try:
                        # 檢查主窗口是否還存在
                        if not self.root.winfo_exists():
                            pygame.mixer.music.stop()
                            break

                        # 更新界面，避免凍結
                        self.root.update()  # 保持 UI 響應
                    except Exception as ui_e:
                        print(f"更新UI時出錯 (可能已關閉): {str(ui_e)}")
                        pygame.mixer.music.stop()
                        break

                    # 檢查是否被手動停止
                    if not self.is_speaking:
                        pygame.mixer.music.stop()
                        break

            except Exception as file_error:
                print(f"處理臨時文件時出錯: {str(file_error)}")
                # 如果臨時文件處理失敗，直接使用原始文件
                try:
                    pygame.mixer.music.load(audio_file)
                    pygame.mixer.music.play()
                    print("使用原始文件直接播放")

                    # 等待播放完成
                    while pygame.mixer.music.get_busy():
                        pygame.time.Clock().tick(10)
                        self.root.update()
                        if not self.is_speaking:
                            pygame.mixer.music.stop()
                            break
                except Exception as direct_play_error:
                    print(f"直接播放原始文件也失敗: {str(direct_play_error)}")
                    raise Exception(f"無法播放音頻: {str(direct_play_error)}")
            finally:
                # 清理臨時文件
                try:
                    if os.path.exists(temp_play_file):
                        os.remove(temp_play_file)
                        print(f"已刪除臨時文件: {temp_play_file}")
                except Exception as cleanup_error:
                    print(f"刪除臨時文件時出錯 (忽略): {str(cleanup_error)}")

        except Exception as e:
            print(f"播放音頻出錯: {str(e)}")
            self.is_speaking = False
            # 只在主窗口存在時顯示錯誤訊息，避免在默書模式結束後出錯
            if not hasattr(self, 'dictation_window') or not self.dictation_window.winfo_exists():
                messagebox.showerror("播放錯誤", f"播放音頻時出錯: {str(e)}")

    def stop_speaking(self):
        """停止朗讀並自動重置音頻系統"""
        print("嘗試停止播放...")

        # 記錄是否是手動停止
        was_manually_stopped = self.is_speaking

        # 立即更新狀態標記
        self.is_speaking = False

        # 只有在明確調用stop_speaking時才重置is_dictation_playing
        if hasattr(self, 'is_dictation_playing'):
            self.is_dictation_playing = False

        # 停止 pygame 播放
        try:
            if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                pygame.mixer.music.stop()
                print("已停止pygame音樂播放")
        except Exception as e:
            print(f"停止pygame播放時出錯 (忽略): {str(e)}")

        # 嘗試停止 pyttsx3 引擎
        try:
            if hasattr(self, 'engine'):
                self.engine.stop()
                print("已停止pyttsx3引擎")
        except Exception as e:
            print(f"停止pyttsx3引擎時出錯 (忽略): {str(e)}")

        # 【修復】移除不必要的臨時引擎創建，這會導致資源衝突和程式卡死
        # 原本這裡有創建臨時引擎的代碼，已移除

        # 重置按钮状态
        try:
            if hasattr(self, 'btn_play') and self.btn_play.winfo_exists():
                self.btn_play.configure(state="normal", text="開始朗讀")
            if hasattr(self, 'btn_stop') and self.btn_stop.winfo_exists():
                self.btn_stop.configure(fg_color="#F44336")
        except Exception as e:
            print(f"重置按钮时出错 (忽略): {str(e)}")

        print("停止播放完成")

        # 如果是手動停止，自動重置音頻系統
        if was_manually_stopped:
            print("檢測到手動停止，自動重置音頻系統")
            # 使用after來確保UI更新後再執行重置
            self.root.after(100, self.reset_audio_system)

    def reset_audio_system(self):
        """徹底重置音頻系統 - 【修復版】保留用戶語音選擇"""
        try:
            print("開始重置音頻系統...")

            # 【修復】先保存當前的語音選擇
            saved_language = self.language_var.get() if hasattr(self, 'language_var') else "zh-HK"
            saved_mandarin_voice = self.mandarin_voice_var.get() if hasattr(self, 'mandarin_voice_var') else ""
            saved_cantonese_voice = self.cantonese_voice_var.get() if hasattr(self, 'cantonese_voice_var') else ""
            saved_english_voice = self.english_voice_var.get() if hasattr(self, 'english_voice_var') else ""

            print(
                f"【保存語音設置】語言={saved_language}, 普通話={saved_mandarin_voice}, 廣東話={saved_cantonese_voice}, 英文={saved_english_voice}")

            # 重置 pygame 混音器
            try:
                pygame.mixer.quit()
                time.sleep(0.3)  # 給系統一些時間釋放資源
                pygame.mixer.init()
                print("已重置 pygame 混音器")
            except Exception as e:
                print(f"重置 pygame 混音器時出錯: {str(e)}")

            # 徹底重建 pyttsx3 引擎
            try:
                # 徹底刪除舊引擎
                if hasattr(self, 'engine'):
                    try:
                        self.engine.stop()
                    except:
                        pass
                    del self.engine

                # 強制垃圾回收
                import gc
                gc.collect()

                # 等待一小段時間
                time.sleep(0.3)

                # 創建全新引擎
                self.engine = pyttsx3.init()
                print("已重置 pyttsx3 引擎")

                # 重新分類所有可用語音（這個函數已修改，不會覆蓋現有選擇）
                self.categorize_available_voices()

                # 添加 gTTS 在線選項
                self.add_gtts_fallback_options()
                # 重命名 gTTS 選項
                self.rename_gtts_options()

            except Exception as e:
                print(f"重置 pyttsx3 引擎時出錯: {str(e)}")

            # 【修復】恢復之前保存的語音選擇
            try:
                if saved_language:
                    self.language_var.set(saved_language)
                if saved_mandarin_voice and hasattr(self, 'mandarin_voice_var'):
                    self.mandarin_voice_var.set(saved_mandarin_voice)
                if saved_cantonese_voice and hasattr(self, 'cantonese_voice_var'):
                    self.cantonese_voice_var.set(saved_cantonese_voice)
                if saved_english_voice and hasattr(self, 'english_voice_var'):
                    self.english_voice_var.set(saved_english_voice)

                print(
                    f"【恢復語音設置】語言={saved_language}, 普通話={saved_mandarin_voice}, 廣東話={saved_cantonese_voice}, 英文={saved_english_voice}")

                # 更新下拉選單
                if hasattr(self, 'update_voice_dropdown'):
                    self.update_voice_dropdown()
            except Exception as e:
                print(f"恢復語音設置時出錯: {str(e)}")

            # 不顯示彈窗，避免頻繁打擾
            print("音頻系統已完全重置")

            return True
        except Exception as e:
            print(f"重置音頻系統時出錯: {str(e)}")
            traceback.print_exc()
            return False

    def split_into_sentences(self, text):
        """根據設置將文本分割成句子、短語或按字數 - 【修復版】支援換行作為停頓位"""

        # 【新增】先按換行符分割文本，每行獨立處理
        # 這樣標題（沒有標點的行）也會被獨立成一個句子
        lines = text.split('\n')

        if self.split_mode.get() == "char_count":
            # 使用字數/單詞數分割
            max_count = self.char_count_var.get()

            # 確保max_count是一個有效的正整數
            try:
                max_count = int(max_count)
                if max_count <= 0:
                    max_count = 5  # 默認設置
            except:
                max_count = 5  # 發生錯誤時使用默認值

            return self.split_by_character_count(text, max_count)
        elif self.split_mode.get() == "sentence":
            # 只使用句號等作為分隔符
            endings = ['.', '。', '!', '！', '?', '？']
        else:  # "phrase"
            # 使用逗號等作為分隔符
            endings = ['.', '。', '!', '！', '?', '？', ';', '；', ',', '，', ':', '：']

        # 【修改】對每一行分別處理
        all_sentences = []

        for line in lines:
            line = line.strip()
            if not line:
                continue  # 跳過空行

            # 檢查這一行是否有標點符號
            has_ending = any(char in line for char in endings)

            if not has_ending:
                # 【新增】如果這一行沒有標點符號（例如標題），整行作為一個句子
                all_sentences.append(line)
            else:
                # 有標點符號，按原有邏輯分割
                current_sentence = ""
                for char in line:
                    current_sentence += char
                    if char in endings:
                        if current_sentence.strip():
                            all_sentences.append(current_sentence.strip())
                        current_sentence = ""

                # 處理這一行最後剩餘的文字（如果沒有結束標記）
                if current_sentence.strip():
                    all_sentences.append(current_sentence.strip())

        # 過濾空白句子和僅包含標點符號的句子
        filtered_sentences = []
        punctuation_chars = ".,;:!?()[]{}\"\"\''-+*/\\<>=@#$%^&_|~`，。！？、；：""''（）【】"

        for s in all_sentences:
            # 檢查是否僅包含標點符號和空白
            stripped = s.strip()
            # 使用循環檢查所有字符是否都是標點符號或空白
            only_punctuation = True
            for c in stripped:
                if c not in punctuation_chars and not c.isspace():
                    only_punctuation = False
                    break

            if stripped and not only_punctuation:
                filtered_sentences.append(s)

        # 如果過濾後沒有句子，則返回原始文本作為一個句子
        if not filtered_sentences and text.strip():
            filtered_sentences = [text.strip()]

        # 【新增】打印分割結果，方便調試
        print(f"=== 文本分割結果 ===")
        for i, s in enumerate(filtered_sentences):
            print(f"  [{i + 1}] {s[:30]}{'...' if len(s) > 30 else ''}")
        print(f"共 {len(filtered_sentences)} 句")

        return filtered_sentences

    def split_by_character_count(self, text, max_chars):
        """
        按字符數分割文本，英文按單詞分割，總是優先在標點處分割
        【修復版】支援換行作為停頓位
        """
        if not text or max_chars <= 0:
            return []

        # 【新增】先按換行符分割，每行獨立處理
        lines = text.split('\n')
        all_segments = []

        # 標點符號列表
        punctuation_marks = ['.', '。', '!', '！', '?', '？', ';', '；', ',', '，', ':', '：']

        for line in lines:
            line = line.strip()
            if not line:
                continue  # 跳過空行

            # 判斷這一行是否主要是英文
            is_english = self.is_english_text(line)

            # 如果這一行比較短（少於 max_chars），直接作為一個段落
            if len(line) <= max_chars:
                all_segments.append(line)
            else:
                # 如果是英文，按單詞分割
                if is_english:
                    segments = self.split_english_by_words(line, max_chars, punctuation_marks)
                else:
                    # 中文或其他文字按字符分割
                    segments = self.split_chinese_by_chars(line, max_chars, punctuation_marks)
                all_segments.extend(segments)

        # 過濾空白段落
        filtered_segments = [s.strip() for s in all_segments if s.strip()]

        # 【新增】打印分割結果，方便調試
        print(f"=== 按字數分割結果 ===")
        for i, s in enumerate(filtered_segments):
            print(f"  [{i + 1}] {s[:30]}{'...' if len(s) > 30 else ''}")
        print(f"共 {len(filtered_segments)} 段")

        return filtered_segments

    def is_english_text(self, text):
        """
        判斷文本是否主要是英文
        """
        english_chars = sum(1 for c in text if ord('a') <= ord(c.lower()) <= ord('z'))
        total_chars = sum(1 for c in text if not c.isspace())

        # 如果英文字符佔比超過50%，認為是英文文本
        return english_chars > total_chars * 0.5 if total_chars > 0 else False

    def split_english_by_words(self, text, max_words, punctuation_marks):
        """
        按單詞數分割英文文本，優先在標點處分割
        """
        words = text.split()
        segments = []
        current_segment = []
        word_count = 0

        for word in words:
            # 檢查單詞結尾是否有標點符號
            has_punctuation = any(word.endswith(p) for p in punctuation_marks)

            current_segment.append(word)
            word_count += 1

            # 達到最大單詞數，或遇到標點符號
            if word_count >= max_words or has_punctuation:
                segments.append(' '.join(current_segment))
                current_segment = []
                word_count = 0

        # 處理剩餘的單詞
        if current_segment:
            segments.append(' '.join(current_segment))

        return segments

    def split_chinese_by_chars(self, text, max_chars, punctuation_marks):
        """
        按字符數分割中文文本，優先在標點處分割
        """
        segments = []
        current_pos = 0
        text_length = len(text)

        while current_pos < text_length:
            # 計算當前段落的結束位置
            end_pos = min(current_pos + max_chars, text_length)

            # 在最大長度範圍內尋找標點符號
            punctuation_pos = -1
            for i in range(current_pos, end_pos):
                if i < text_length and text[i] in punctuation_marks:
                    punctuation_pos = i

            # 如果找到標點符號，在標點符號後分割
            if punctuation_pos != -1:
                segments.append(text[current_pos:punctuation_pos + 1])
                current_pos = punctuation_pos + 1
                continue

            # 如果沒找到標點符號，就按照最大字數分割
            if current_pos + max_chars < text_length:
                segments.append(text[current_pos:end_pos])
            else:
                # 最後一段
                segments.append(text[current_pos:])

            current_pos = end_pos

        # 過濾空白段落
        return [s for s in segments if s.strip()]

    def start_dictation(self):
        """開始默書模式，隱藏文字並顯示控制視窗"""
        # 获取当前文本
        text = self.text_box.get("0.0", "end").strip()
        if not text:
            messagebox.showwarning("警告", "沒有文字可以默書")
            return

        # 将文本拆分成句子
        self.dictation_sentences = self.split_into_sentences(text)
        if not self.dictation_sentences:
            messagebox.showwarning("警告", "無法分割文本為句子")
            return

        # 初始化句子索引 - 稍後會由用戶輸入
        self.current_sentence_index = 0

        # 先最小化主窗口
        self.root.iconify()

        # 创建默书视窗
        self.dictation_window = ctk.CTkToplevel(self.root)
        self.dictation_window.title("默書模式")

        # 設定視窗初始大小和位置
        screen_width = self.dictation_window.winfo_screenwidth()
        screen_height = self.dictation_window.winfo_screenheight()
        window_width = 880
        window_height = 1080
        position_x = int(screen_width / 2 - window_width / 2)
        position_y = int(screen_height / 2 - window_height / 2)

        # 設定初始幾何尺寸
        self.dictation_window.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")

        # 設為全螢幕並置頂
        self.dictation_window.attributes('-fullscreen', True)
        self.dictation_window.attributes('-topmost', True)

        # 建立界面元素
        frame = ctk.CTkFrame(self.dictation_window)
        frame.pack(fill="both", expand=True, padx=20, pady=20)

        # 在頂部添加控制按鈕
        top_controls = ctk.CTkFrame(frame, fg_color="transparent")
        top_controls.pack(anchor="ne", padx=10, pady=5)

        # 退出全螢幕按鈕
        def toggle_fullscreen():
            is_fullscreen = self.dictation_window.attributes('-fullscreen')

            if is_fullscreen:
                # 如果當前是全螢幕，則退出全螢幕並恢復到指定尺寸
                self.dictation_window.attributes('-fullscreen', False)
                # 恢復到固定尺寸 1200x900，並置中
                self.dictation_window.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")
                fullscreen_btn.configure(text="全螢幕顯示", fg_color="#4CAF50")
            else:
                # 如果當前不是全螢幕，則進入全螢幕
                self.dictation_window.attributes('-fullscreen', True)
                fullscreen_btn.configure(text="退出全螢幕", fg_color="#FF9800")

        fullscreen_btn = ctk.CTkButton(
            top_controls,
            text="退出全螢幕",
            command=toggle_fullscreen,
            width=100,
            height=30,
            fg_color="#FF9800",
            hover_color="#F57C00"
        )
        fullscreen_btn.pack(side="right", padx=5)

        # 添加 F11 键切换全屏
        self.dictation_window.bind("<F11>", lambda event: toggle_fullscreen())
        # 添加 F12 键退出全屏但不关闭窗口
        self.dictation_window.bind("<F12>", lambda event: (
            self.dictation_window.attributes('-fullscreen', False),
            self.dictation_window.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")
        ))

        # 提示標籤
        hint_label = ctk.CTkLabel(
            frame,
            text="文字已隱藏，點擊播放下一句",
            font=("Arial", 16, "bold")
        )
        hint_label.pack(pady=15)

        # 添加起始句子選擇區域 - 新增加的部分
        start_sentence_frame = ctk.CTkFrame(frame)
        start_sentence_frame.pack(fill="x", padx=10, pady=10)

        start_sentence_label = ctk.CTkLabel(
            start_sentence_frame,
            text="起始句子設定",
            font=("Arial", 14, "bold")
        )
        start_sentence_label.pack(anchor="w", padx=10, pady=5)

        input_frame = ctk.CTkFrame(start_sentence_frame, fg_color="transparent")
        input_frame.pack(fill="x", padx=10, pady=5)

        start_label = ctk.CTkLabel(input_frame, text="從第幾句開始 (文字框中的編號):", anchor="w")
        start_label.pack(side="left", padx=5)

        # 創建輸入框
        self.start_sentence_var = ctk.StringVar(value="1")  # 預設從第1句開始
        start_entry = ctk.CTkEntry(
            input_frame,
            width=60,
            textvariable=self.start_sentence_var
        )
        start_entry.pack(side="left", padx=5)

        # 添加 Enter 鍵綁定
        start_entry.bind("<Return>", lambda event: set_start_sentence())

        total_sentences_label = ctk.CTkLabel(
            input_frame,
            text=f"(共 {len(self.dictation_sentences)} 句)"
        )
        total_sentences_label.pack(side="left", padx=5)

        # 確認按鈕
        def set_start_sentence():
            try:
                start_idx = int(self.start_sentence_var.get()) - 1  # 轉為0基索引
                if 0 <= start_idx < len(self.dictation_sentences):
                    # 設置當前句子索引
                    self.current_sentence_index = start_idx + 1

                    # 更新進度顯示
                    self.progress_label.configure(
                        text=f"進度: {start_idx + 1}/{len(self.dictation_sentences)}"
                    )

                    # 確保輸入框的值與當前索引同步
                    self.start_sentence_var.set(str(start_idx + 1))

                    # 重設播放歷史
                    self.played_history = []

                    # 重要：立即更新按鈕狀態 - 新增
                    self.update_replay_buttons()



                else:
                    # 使用同樣的自訂訊息視窗來顯示錯誤
                    error_window = ctk.CTkToplevel(self.dictation_window)
                    error_window.title("錯誤")
                    error_window.geometry("300x150")
                    error_window.resizable(False, False)

                    # 確保訊息視窗置頂
                    error_window.attributes('-topmost', True)

                    # 計算置中位置
                    window_x = self.dictation_window.winfo_rootx() + (self.dictation_window.winfo_width() // 2) - 150
                    window_y = self.dictation_window.winfo_rooty() + (self.dictation_window.winfo_height() // 2) - 75
                    error_window.geometry(f"+{window_x}+{window_y}")

                    # 添加訊息和按鈕
                    message_frame = ctk.CTkFrame(error_window)
                    message_frame.pack(fill="both", expand=True, padx=20, pady=20)

                    message_label = ctk.CTkLabel(
                        message_frame,
                        text=f"請輸入1到{len(self.dictation_sentences)}之間的數字",
                        font=("Arial", 14),
                        wraplength=250
                    )
                    message_label.pack(pady=15)

                    ok_button = ctk.CTkButton(
                        message_frame,
                        text="確定",
                        command=error_window.destroy,
                        width=100
                    )
                    ok_button.pack(pady=10)

                    # 添加 Enter 鍵綁定到整個視窗
                    error_window.bind("<Return>", lambda event: error_window.destroy())

                    # 讓視窗獲取焦點，這樣 Enter 鍵綁定才能生效
                    error_window.focus_force()
                    error_window.grab_set()
            except ValueError:
                # 同樣為數值錯誤創建自訂視窗
                error_window = ctk.CTkToplevel(self.dictation_window)
                error_window.title("錯誤")
                error_window.geometry("300x150")
                error_window.resizable(False, False)

                # 確保訊息視窗置頂
                error_window.attributes('-topmost', True)

                # 計算置中位置
                window_x = self.dictation_window.winfo_rootx() + (self.dictation_window.winfo_width() // 2) - 150
                window_y = self.dictation_window.winfo_rooty() + (self.dictation_window.winfo_height() // 2) - 75
                error_window.geometry(f"+{window_x}+{window_y}")

                # 添加訊息和按鈕
                message_frame = ctk.CTkFrame(error_window)
                message_frame.pack(fill="both", expand=True, padx=20, pady=20)

                message_label = ctk.CTkLabel(
                    message_frame,
                    text="請輸入有效的數字",
                    font=("Arial", 14)
                )
                message_label.pack(pady=15)

                ok_button = ctk.CTkButton(
                    message_frame,
                    text="確定",
                    command=error_window.destroy,
                    width=100
                )
                ok_button.pack(pady=10)

                # 強制獲取焦點
                error_window.focus_force()
                error_window.grab_set()

        confirm_btn = ctk.CTkButton(
            input_frame,
            text="確認",
            command=set_start_sentence,
            width=80,
            fg_color="#2196F3",
            hover_color="#1976D2"
        )
        confirm_btn.pack(side="left", padx=10)

        # 重要：直接获取主程序当前的设置值
        current_repeat_count = self.repeat_count_var.get()
        current_repeat_delay = self.repeat_delay_var.get()

        # 輸出調試訊息
        print(f"从主程序继承设置 - 重复次数: {current_repeat_count}, 间隔: {current_repeat_delay}")

        # 重複播放設置區域
        repeat_frame = ctk.CTkFrame(frame)
        repeat_frame.pack(fill="x", padx=10, pady=10)

        repeat_title = ctk.CTkLabel(
            repeat_frame,
            text="播放設置",  # 改為「播放設置」而不是「重複播放設置」
            font=("Arial", 14, "bold")
        )
        repeat_title.pack(anchor="w", padx=10, pady=5)

        # 重複設置 - 第一行
        repeat_count_frame = ctk.CTkFrame(repeat_frame, fg_color="transparent")
        repeat_count_frame.pack(fill="x", padx=10, pady=5)

        repeat_count_label = ctk.CTkLabel(repeat_count_frame, text="重複次數:", anchor="w")
        repeat_count_label.pack(side="left", padx=5)

        # 创建默书模式专用变量并设置值
        self.dictation_repeat_count_var = ctk.IntVar(value=current_repeat_count)

        # 使用下拉菜单替代Spinbox
        # 【修復】改為 self 屬性，讓上下鍵可以更新顯示
        self.dictation_repeat_count_option = ctk.CTkOptionMenu(
            repeat_count_frame,
            values=["1", "2", "3", "4", "5"],
            command=lambda choice: self.dictation_repeat_count_var.set(int(choice))
        )
        self.dictation_repeat_count_option.set(str(current_repeat_count))
        self.dictation_repeat_count_option.pack(side="left", padx=10)

        # 间隔设置 - 第二行
        repeat_delay_frame = ctk.CTkFrame(repeat_frame, fg_color="transparent")
        repeat_delay_frame.pack(fill="x", padx=10, pady=5)

        repeat_delay_label = ctk.CTkLabel(repeat_delay_frame, text="間隔秒數:", anchor="w")
        repeat_delay_label.pack(side="left", padx=5)

        # 创建默书模式专用变量并设置值
        self.dictation_repeat_delay_var = ctk.IntVar(value=current_repeat_delay)

        # 使用下拉菜单替代Spinbox
        repeat_delay_option = ctk.CTkOptionMenu(
            repeat_delay_frame,
            values=["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
            command=lambda choice: self.dictation_repeat_delay_var.set(int(choice))
        )
        repeat_delay_option.set(str(current_repeat_delay))
        repeat_delay_option.pack(side="left", padx=10)

        # 新增：朗讀標點符號選項
        punctuation_frame = ctk.CTkFrame(repeat_frame, fg_color="transparent")
        punctuation_frame.pack(fill="x", padx=10, pady=5)

        # 創建默書模式專用變量並從主程式繼承值
        self.dictation_read_punctuation = ctk.BooleanVar(
            value=self.read_punctuation.get() if hasattr(self, 'read_punctuation') else False)

        punctuation_check = ctk.CTkCheckBox(
            punctuation_frame,
            text="朗讀標點符號",
            variable=self.dictation_read_punctuation
        )
        punctuation_check.pack(side="left", padx=5)

        # 添加說明文字
        punctuation_hint = ctk.CTkLabel(
            punctuation_frame,
            text="(例如：逗號、句號、問號等)",
            text_color=("gray50", "gray70"),
            font=("Arial", 12)
        )
        punctuation_hint.pack(side="left", padx=5)

        # 添加自动播放下一句选项
        auto_play_frame = ctk.CTkFrame(repeat_frame, fg_color="transparent")
        auto_play_frame.pack(fill="x", padx=10, pady=5)

        # 创建变量存储自动播放状态
        self.auto_play_next_var = ctk.BooleanVar(value=False)

        # 添加复选框
        auto_play_check = ctk.CTkCheckBox(
            auto_play_frame,
            text="完成後自動播放下一句",
            variable=self.auto_play_next_var
        )
        auto_play_check.pack(side="left", padx=5)

        # 自动播放延迟设置
        auto_play_delay_label = ctk.CTkLabel(auto_play_frame, text="延遲(秒):", anchor="w")
        auto_play_delay_label.pack(side="left", padx=10)

        # 自动播放延迟时间 (默认2秒)
        self.auto_play_delay_var = ctk.IntVar(value=1)

        # 预设值列表
        default_delay_values = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "15", "20", "30", "60"]
        self.current_delay_values = default_delay_values.copy()  # 当前可选值列表

        # 下拉选单
        self.auto_play_delay_option = ctk.CTkOptionMenu(
            auto_play_frame,
            values=self.current_delay_values,
            command=lambda choice: self.auto_play_delay_var.set(int(choice))
        )
        self.auto_play_delay_option.set("1")
        self.auto_play_delay_option.pack(side="left", padx=5)

        # 或者直接输入数字
        delay_entry_label = ctk.CTkLabel(auto_play_frame, text="或直接輸入:", anchor="w")
        delay_entry_label.pack(side="left", padx=(10, 5))

        # 用于输入数字的框
        self.delay_entry = ctk.CTkEntry(
            auto_play_frame,
            width=50,
            placeholder_text="秒數"
        )
        self.delay_entry.pack(side="left")

        # 添加 Enter 鍵綁定
        self.delay_entry.bind("<Return>", lambda event: set_custom_delay())

        # 确认按钮
        def set_custom_delay():
            try:
                value = int(self.delay_entry.get())
                if value > 0:
                    # 将输入值转为字符串
                    value_str = str(value)

                    # 更新变量值
                    self.auto_play_delay_var.set(value)

                    # 如果输入的值不在当前选项中，添加它
                    if value_str not in self.current_delay_values:
                        # 添加新值并排序
                        self.current_delay_values.append(value_str)
                        self.current_delay_values.sort(key=int)
                        # 更新下拉菜单选项
                        self.auto_play_delay_option.configure(values=self.current_delay_values)

                    # 设置下拉菜单显示当前值
                    self.auto_play_delay_option.set(value_str)

                    # 清空输入框
                    self.delay_entry.delete(0, "end")
                else:
                    # 如果输入无效，保持原值并提示用户
                    self.delay_entry.delete(0, "end")
                    self.delay_entry.insert(0, "請輸入數字")

                    # 2秒后清除错误提示
                    self.root.after(2000, lambda: self.delay_entry.delete(0, "end"))
            except ValueError:
                # 如果输入无效，保持原值并提示用户
                self.delay_entry.delete(0, "end")
                self.delay_entry.insert(0, "請輸入數字")

                # 2秒后清除错误提示
                self.root.after(2000, lambda: self.delay_entry.delete(0, "end"))

        delay_confirm_btn = ctk.CTkButton(
            auto_play_frame,
            text="確定",
            command=set_custom_delay,
            width=50,
            height=24
        )
        delay_confirm_btn.pack(side="left", padx=5)

        # 添加語速控制到重複播放設置區域
        speed_frame = ctk.CTkFrame(repeat_frame, fg_color="transparent")
        speed_frame.pack(fill="x", padx=10, pady=5)

        speed_label = ctk.CTkLabel(speed_frame, text="語速控制:", anchor="w")
        speed_label.pack(side="left", padx=5)

        # 創建新的語速滑塊專門用於默書模式，複製主界面的語速值
        self.dictation_speed_scale = ctk.CTkSlider(
            speed_frame,
            from_=50,
            to=300,
            number_of_steps=25,
            width=200
        )
        self.dictation_speed_scale.set(self.speed_scale.get())
        self.dictation_speed_scale.pack(side="left", padx=10, pady=5)

        # 显示当前语速值
        self.dictation_speed_label = ctk.CTkLabel(
            speed_frame,
            text=f"{int(self.speed_scale.get())}%",
            width=40
        )
        self.dictation_speed_label.pack(side="left", padx=5)

        # 绑定滑块值变化事件
        self.dictation_speed_scale.configure(command=self.update_dictation_speed_label)

        # 鍵盤快捷鍵提示
        # 鍵盤快捷鍵提示
        keyboard_hint_frame = ctk.CTkFrame(frame)
        keyboard_hint_frame.pack(fill="x", padx=10, pady=10)

        keyboard_title = ctk.CTkLabel(
            keyboard_hint_frame,
            text="鍵盤控制",
            font=("Arial", 14, "bold")
        )
        keyboard_title.pack(anchor="w", padx=10, pady=5)

        # 創建左右兩列的框架
        keyboard_columns_frame = ctk.CTkFrame(keyboard_hint_frame, fg_color="transparent")
        keyboard_columns_frame.pack(fill="x", padx=10, pady=2)

        # 左側列表
        left_keys_frame = ctk.CTkFrame(keyboard_columns_frame, fg_color="transparent")
        left_keys_frame.pack(side="left", fill="both", expand=True, padx=5)

        # 右側列表
        right_keys_frame = ctk.CTkFrame(keyboard_columns_frame, fg_color="transparent")
        right_keys_frame.pack(side="right", fill="both", expand=True, padx=5)

        # 【修改】根據用戶設定顯示按鍵提示
        # 按鍵顯示名稱對照
        key_display = {
            "space": "Space",
            "Return": "Enter",
            "BackSpace": "Backspace",
            "Home": "Home",
            "End": "End",
            "Prior": "PageUp",
            "Next": "PageDown",
            "Delete": "Delete",
            "Insert": "Insert",
            "Tab": "Tab",
            "Shift_L": "Shift(左)",
            "Shift_R": "Shift(右)"
        }

        play_key = self.key_bindings.get("play_next", "space")
        replay_key = self.key_bindings.get("replay_current", "End")
        prev_key = self.key_bindings.get("replay_previous", "BackSpace")
        restart_key = self.key_bindings.get("restart", "Home")

        # 獲取顯示名稱
        play_display = key_display.get(play_key, play_key.upper() if len(play_key) == 1 else play_key)
        replay_display = key_display.get(replay_key, replay_key.upper() if len(replay_key) == 1 else replay_key)
        prev_display = key_display.get(prev_key, prev_key.upper() if len(prev_key) == 1 else prev_key)
        restart_display = key_display.get(restart_key, restart_key.upper() if len(restart_key) == 1 else restart_key)

        # 將鍵盤快捷鍵分為左右兩列顯示
        left_key_hints = [
            f"{play_display} = 播放下一句",
            f"{replay_display} = 重播當前句",
            f"{prev_display} = 重播上一句",
            f"{restart_display} = 重新開始"
        ]

        right_key_hints = [
            "← → = 調整語速",
            "↑ ↓ = 調整重複次數",
            "F11 = 切換全螢幕",
            "Esc = 結束默書"
        ]

        # 添加左側快捷鍵
        for hint in left_key_hints:
            ctk.CTkLabel(
                left_keys_frame,
                text=hint,
                anchor="w",
                font=("Arial", 12)
            ).pack(fill="x", padx=10, pady=2)

        # 添加右側快捷鍵
        for hint in right_key_hints:
            ctk.CTkLabel(
                right_keys_frame,
                text=hint,
                anchor="w",
                font=("Arial", 12)
            ).pack(fill="x", padx=10, pady=2)

        # 進度顯示框架
        progress_frame = ctk.CTkFrame(frame, fg_color="transparent")
        progress_frame.pack(pady=10)

        # 進度標籤
        self.progress_label = ctk.CTkLabel(
            progress_frame,
            text=f"進度: 1/{len(self.dictation_sentences)}",
            font=("Arial", 14)
        )
        self.progress_label.pack(side="left", padx=(0, 10))

        # 添加倒數計時器標籤，初始為空
        self.countdown_label = ctk.CTkLabel(
            progress_frame,
            text="",
            font=("Arial", 14),
            text_color=("green", "#00CC00")
        )
        self.countdown_label.pack(side="left")

        # 播放按鈕
        self.play_button = ctk.CTkButton(
            frame,
            text="播放下一句",
            command=self.play_next_sentence,
            width=800,
            height=150,
            fg_color="#4CAF50",
            hover_color="#3d8b40",
            font=("Arial", 34, "bold")
        )
        self.play_button.pack(pady=15)

        # 记录播放历史，用于返回功能
        self.played_history = []

        # 控制按钮框架
        control_frame = ctk.CTkFrame(frame)
        control_frame.pack(pady=10)

        # 返回上一句按钮
        self.replay_one_button = ctk.CTkButton(
            control_frame,
            text="重播",
            command=lambda: self.replay_previous(1),
            width=200,
            height=80,
            state="disabled",  # 初始時禁用
            fg_color="#2196F3",
            hover_color="#1976D2",
            font=("Arial", 34, "bold")
        )
        self.replay_one_button.pack(side="left", padx=5)

        # 返回上兩句按鈕
        self.replay_two_button = ctk.CTkButton(
            control_frame,
            text="重播上一句",
            command=lambda: self.replay_previous(2),
            width=200,
            height=80,
            state="disabled",  # 初始時禁用
            fg_color="#2196F3",
            hover_color="#1976D2",
            font=("Arial", 34, "bold")
        )
        self.replay_two_button.pack(side="left", padx=5)

        # 添加重新开始按钮
        self.restart_button = ctk.CTkButton(
            control_frame,
            text="重新開始",
            command=self.restart_dictation,
            width=200,
            height=80,
            fg_color="#FF9800",
            hover_color="#F57C00",
            font=("Arial", 34, "bold")
        )
        self.restart_button.pack(side="left", padx=5)

        # 添加停止按鈕（和"停止朗讀"相似功能）
        self.dictation_stop_button = ctk.CTkButton(
            control_frame,
            text="停止播放",
            command=self.stop_dictation_playing,
            width=200,
            height=80,
            fg_color="#F44336",  # 紅色
            hover_color="#D32F2F",
            font=("Arial", 34, "bold")
        )
        self.dictation_stop_button.pack(side="left", padx=5)

        # 結束按鈕
        end_frame = ctk.CTkFrame(frame, fg_color="transparent")
        end_frame.pack(pady=10)

        end_button = ctk.CTkButton(
            end_frame,
            text="結束默書",
            command=self.end_dictation,
            width=150,
            fg_color="#F44336",
            hover_color="#D32F2F"
        )
        end_button.pack()

        # 設置默書視窗關閉時的行為
        self.dictation_window.protocol("WM_DELETE_WINDOW", self.end_dictation)

        # 默書播放狀態
        self.is_dictation_playing = False

        # 【修改】使用自定義按鍵綁定
        # 播放下一句
        play_next_key = self.key_bindings.get("play_next", "space")
        self.dictation_window.bind(f"<{play_next_key}>", self.handle_space_key)

        # 重播當前句
        replay_current_key = self.key_bindings.get("replay_current", "End")
        self.dictation_window.bind(f"<{replay_current_key}>", self.handle_end_key)

        # 重播上一句
        replay_previous_key = self.key_bindings.get("replay_previous", "BackSpace")
        self.dictation_window.bind(f"<{replay_previous_key}>", self.handle_backspace_key)

        # 重新開始
        restart_key = self.key_bindings.get("restart", "Home")
        self.dictation_window.bind(f"<{restart_key}>", self.handle_home_key)

        # 固定按鍵（不可自定義）
        self.dictation_window.bind("<Left>", self.handle_left_key)  # 左方向鍵 - 降低語速
        self.dictation_window.bind("<Right>", self.handle_right_key)  # 右方向鍵 - 提高語速
        self.dictation_window.bind("<Escape>", self.handle_escape_key)  # ESC鍵 - 結束默書

        # 添加上下方向鍵控制重複次數
        self.dictation_window.bind("<Up>", self.handle_up_key)  # 上方向鍵 - 增加重複次數
        self.dictation_window.bind("<Down>", self.handle_down_key)  # 下方向鍵 - 減少重複次數

        # 顯示當前按鍵設定
        print(f"=== 當前按鍵設定 ===")
        print(f"  播放下一句: {play_next_key}")
        print(f"  重播當前句: {replay_current_key}")
        print(f"  重播上一句: {replay_previous_key}")
        print(f"  重新開始: {restart_key}")

        # 設置焦點到窗口，這樣鍵盤事件能正常觸發
        self.dictation_window.focus_set()

    def stop_dictation_playing(self):
        """停止當前句子的播放，立即更新界面並在背後進行重置"""
        try:
            print("停止播放中...")

            # 設定標誌
            self.is_speaking = False
            self.is_dictation_playing = False

            # 立即嘗試停止播放
            try:
                if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                    pygame.mixer.music.stop()
                    print("已停止 pygame 音樂播放")
            except Exception as e:
                print(f"停止 pygame 播放時出錯: {str(e)}")

            try:
                if hasattr(self, 'engine'):
                    self.engine.stop()
                    print("已停止 pyttsx3 引擎")
            except Exception as e:
                print(f"停止 pyttsx3 引擎時出錯: {str(e)}")

            # 添加一個防護標記，表示最近執行過停止操作
            self.recently_stopped = True

            # 延遲短時間後，恢復按鈕狀態
            self.root.after(200, self.post_stop_restore)

            # 使用後台任務處理等待和重置
            self.root.after(10, self.delayed_audio_reset)

            print("已安排界面狀態更新")

        except Exception as e:
            print(f"停止播放時出錯: {str(e)}")
            traceback.print_exc()
            self.recently_stopped = True
            self.root.after(200, self.post_stop_restore)

    def post_stop_restore(self):
        """停止後的狀態恢復，確保正確設置按鈕狀態"""
        try:
            # 恢復按鈕狀態
            self.enable_playback_buttons()

            # 在短時間內阻止新的播放開始
            self.root.after(300, self.clear_stop_flag)

            print("已恢復按鈕狀態")
        except Exception as e:
            print(f"恢復按鈕狀態時出錯: {str(e)}")

    def clear_stop_flag(self):
        """清除停止防護標記"""
        if hasattr(self, 'recently_stopped'):
            self.recently_stopped = False
        print("已清除停止防護標記")

    def delayed_audio_reset(self):
        """在背後執行等待和音頻重置"""
        try:
            # 等待一段時間
            print("背後等待讓音頻系統釋放資源...")
            time.sleep(1.0)

            # 重置音頻系統
            print("背後進行音頻系統重置...")
            self.reset_audio_system()

            print("背後音頻重置完成")
        except Exception as e:
            print(f"背後音頻重置時出錯: {str(e)}")

    # 添加一個新的處理函數來顯示 gTTS 語速控制無效的提示
    def handle_gtts_speed_key(self, event):
        """處理 gTTS 語音下按左右方向鍵的事件"""
        # 創建一個臨時標籤顯示提示，然後短時間後自動消失
        if hasattr(self, 'gtts_speed_hint') and self.gtts_speed_hint.winfo_exists():
            # 如果提示已存在，不重複創建
            return

        try:
            # 在窗口底部中央創建提示標籤
            self.gtts_speed_hint = ctk.CTkLabel(
                self.dictation_window,
                text="gTTS 語音不支援速度控制",
                text_color=("red", "#FF5555"),
                font=("Arial", 14, "bold"),
                corner_radius=8,
                fg_color=("gray90", "gray20"),
                padx=10,
                pady=5
            )

            # 計算位置使標籤在窗口底部中央
            window_width = self.dictation_window.winfo_width()
            window_height = self.dictation_window.winfo_height()

            hint_width = 200  # 估計標籤寬度
            hint_height = 30  # 估計標籤高度

            x_pos = (window_width - hint_width) // 2
            y_pos = window_height - hint_height - 50  # 底部上方 50 像素

            self.gtts_speed_hint.place(x=x_pos, y=y_pos)

            # 2 秒後自動移除提示
            self.root.after(2000, self.remove_gtts_hint)
        except Exception as e:
            print(f"顯示 gTTS 提示時出錯 (忽略): {str(e)}")

    def remove_gtts_hint(self):
        """移除 gTTS 語速提示標籤"""
        try:
            if hasattr(self, 'gtts_speed_hint') and self.gtts_speed_hint.winfo_exists():
                self.gtts_speed_hint.destroy()
                delattr(self, 'gtts_speed_hint')
        except Exception as e:
            print(f"移除 gTTS 提示時出錯 (忽略): {str(e)}")

    def update_dictation_speed_label(self, value):
        """更新默書模式中的語速顯示標籤"""
        self.dictation_speed_label.configure(text=f"{int(value)}%")

    # 修改 restart_dictation 方法
    def restart_dictation(self):
        """重新从第一句开始默書，並保持原有的語音選擇"""
        try:
            print("執行重新開始操作...")

            # 先禁用重新開始按鈕，防止連續點擊
            if hasattr(self, 'restart_button') and self.restart_button.winfo_exists():
                self.restart_button.configure(state="disabled")

            # 檢查是否有保存的完成時語音設置 - 新增部分
            has_completion_settings = hasattr(self, 'last_completion_language') and hasattr(self,
                                                                                            'last_completion_voice_id')

            # 優先使用完成時保存的設置
            if has_completion_settings:
                current_language = self.last_completion_language
                current_voice_id = self.last_completion_voice_id
                was_using_gtts = self.was_using_gtts_at_completion
                print(
                    f"使用保存的完成時語音設置: 語言={current_language}, 語音ID={current_voice_id}, 是否gTTS={was_using_gtts}")
            else:
                # 否則使用當前設置
                current_language = self.language_var.get()
                current_voice_id = None

                if current_language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                    current_voice_id = self.mandarin_voice_var.get()
                elif current_language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                    current_voice_id = self.cantonese_voice_var.get()
                elif current_language == "en" and hasattr(self, 'english_voice_var'):
                    current_voice_id = self.english_voice_var.get()

                # 檢查是否為 gTTS 語音
                was_using_gtts = current_voice_id and current_voice_id.startswith("gtts_")
                print(
                    f"使用當前語音設置: 語言={current_language}, 語音ID={current_voice_id}, 是否gTTS={was_using_gtts}")

            # 1. 首先像 stop_speaking 一樣停止正在進行的播放
            print("嘗試停止播放...")

            # 更新狀態標記
            self.is_speaking = False
            self.is_dictation_playing = False

            # 停止 pygame 播放
            try:
                if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                    pygame.mixer.music.stop()
                    print("已停止pygame音樂播放")
            except Exception as e:
                print(f"停止pygame播放時出錯 (忽略): {str(e)}")

            # 嘗試停止 pyttsx3 引擎
            try:
                if hasattr(self, 'engine'):
                    self.engine.stop()
                    print("已停止pyttsx3引擎")
            except Exception as e:
                print(f"停止pyttsx3引擎時出錯 (忽略): {str(e)}")

            # 【修復】移除不必要的臨時引擎創建，這會導致資源衝突
            # 原本這裡有創建臨時引擎的代碼，已移除

            print("停止播放完成")

            # 2. 重置音頻系統
            self.reset_audio_system()

            # 3. 恢復原來的語音設置 - 重要部分
            if was_using_gtts:
                # 首先確保重新加載所有 gTTS 選項
                self.add_gtts_fallback_options()
                self.rename_gtts_options()

                # 設置語言回到原來的語言
                self.language_var.set(current_language)

                # 特別處理英文 gTTS 選項
                if current_language == "en" and current_voice_id == "gtts_en":
                    # 確保英文 gTTS 選項存在
                    found = False
                    for voice in self.voice_categories["en"]:
                        if voice["id"] == "gtts_en":
                            found = True
                            break

                    if not found:
                        # 如果沒有找到，手動添加
                        self.voice_categories["en"].append({
                            "id": "gtts_en",
                            "name": "gTTS Online (英文)",
                            "display_name": "Alyssa (英文)",
                            "is_online": True
                        })
                        print("手動添加 gTTS 英文選項 (重新開始過程)")

                    # 設置英文語音變數
                    if hasattr(self, 'english_voice_var'):
                        self.english_voice_var.set("gtts_en")
                        print("已設置英文語音變數為 gtts_en")
                elif current_language == "zh-HK" and current_voice_id == "gtts_zh_hk":
                    # 特別處理廣東話 gTTS 選項
                    if hasattr(self, 'cantonese_voice_var'):
                        self.cantonese_voice_var.set("gtts_zh_hk")
                        print("已設置廣東話語音變數為 gtts_zh_hk")
                elif current_language == "zh-CN" and current_voice_id.startswith("gtts_"):
                    # 特別處理普通話 gTTS 選項
                    if hasattr(self, 'mandarin_voice_var'):
                        self.mandarin_voice_var.set(current_voice_id)
                        print(f"已設置普通話語音變數為 {current_voice_id}")

                # 更新下拉選單
                if hasattr(self, 'update_voice_dropdown'):
                    self.update_voice_dropdown()

                # 使用 dictation_window 的 after 方法延遲檢查
                if hasattr(self, 'dictation_window') and self.dictation_window.winfo_exists():
                    self.dictation_window.after(300, lambda: self.confirm_gtts_selection_in_dictation(current_language,
                                                                                                      current_voice_id))

            # 4. 重置句子索引到第一句
            self.current_sentence_index = 0

            # 5. 清空播放历史
            self.played_history = []

            # 6. 更新進度顯示
            if hasattr(self, 'progress_label') and self.progress_label.winfo_exists():
                self.progress_label.configure(text=f"進度: 1/{len(self.dictation_sentences)}")

            # 7. 更新输入框中的数字
            if hasattr(self, 'start_sentence_var'):
                self.start_sentence_var.set("1")

            # 8. 恢復按鈕狀態
            if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                self.play_button.configure(text="播放第一句", fg_color="#4CAF50", state="normal")

            if hasattr(self, 'restart_button') and self.restart_button.winfo_exists():
                self.restart_button.configure(state="normal")

            # 更新重播按鈕狀態，但因為是第一句，所以應該禁用它們
            if hasattr(self, 'replay_one_button') and self.replay_one_button.winfo_exists():
                self.replay_one_button.configure(state="disabled")

            if hasattr(self, 'replay_two_button') and self.replay_two_button.winfo_exists():
                self.replay_two_button.configure(state="disabled")

            # 顯示成功消息
            info_window = ctk.CTkToplevel(self.dictation_window)
            info_window.title("重新開始")
            info_window.geometry("300x150")
            info_window.resizable(False, False)

            # 确保消息窗口置顶
            info_window.attributes('-topmost', True)

            # 计算居中位置
            window_x = self.dictation_window.winfo_rootx() + (self.dictation_window.winfo_width() // 2) - 150
            window_y = self.dictation_window.winfo_rooty() + (self.dictation_window.winfo_height() // 2) - 75
            info_window.geometry(f"+{window_x}+{window_y}")

            # 添加消息和按钮
            message_frame = ctk.CTkFrame(info_window)
            message_frame.pack(fill="both", expand=True, padx=20, pady=20)

            message_label = ctk.CTkLabel(
                message_frame,
                text="已重置至第一句，並已重置音頻系統\n請點擊播放按鈕開始",
                font=("Arial", 14),
                wraplength=250
            )
            message_label.pack(pady=15)

            ok_button = ctk.CTkButton(
                message_frame,
                text="確定",
                command=info_window.destroy,
                width=100
            )
            ok_button.pack(pady=10)

            # 强制获取焦点
            info_window.focus_force()
            info_window.grab_set()

        except Exception as e:
            print(f"重新開始時出錯: {str(e)}")
            traceback.print_exc()
            messagebox.showerror("錯誤", f"重新開始時出錯: {str(e)}")

            # 確保按鈕狀態恢復
            if hasattr(self, 'restart_button') and self.restart_button.winfo_exists():
                self.restart_button.configure(state="normal")
            if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                self.play_button.configure(state="normal", text="播放下一句")
            self.update_replay_buttons()

    # 添加在默書模式內確認語音設置的方法
    def confirm_gtts_selection_in_dictation(self, language, voice_id):
        """確認默書模式中的 gTTS 語音選擇是否正確"""
        try:
            print(f"確認默書模式中的 gTTS 語音選擇: 語言={language}, 語音ID={voice_id}")

            if not voice_id or not voice_id.startswith("gtts_"):
                return

            # 獲取當前選擇的語音
            current_voice_id = None
            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                current_voice_id = self.mandarin_voice_var.get()
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                current_voice_id = self.cantonese_voice_var.get()
            elif language == "en" and hasattr(self, 'english_voice_var'):
                current_voice_id = self.english_voice_var.get()

            print(f"默書模式中當前選擇的語音ID: {current_voice_id}, 目標語音ID: {voice_id}")

            # 如果不匹配，強制設置
            if current_voice_id != voice_id:
                if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                    self.mandarin_voice_var.set(voice_id)
                elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                    self.cantonese_voice_var.set(voice_id)
                elif language == "en" and hasattr(self, 'english_voice_var'):
                    self.english_voice_var.set(voice_id)

                print(f"已在默書模式中強制設置語音ID為: {voice_id}")

            # 測試是否能夠使用 gTTS
            print("將測試默書模式中是否可以使用 gTTS 語音...")
            test_text = "測試" if language.startswith("zh") else "test"

            # 確認是否能夠識別為 gTTS
            is_gtts = self.check_if_current_voice_is_gtts()
            print(f"默書模式中的語音識別為 gTTS: {is_gtts}")

        except Exception as e:
            print(f"確認默書模式中的 gTTS 語音選擇時出錯: {str(e)}")
            traceback.print_exc()

    def disable_all_buttons(self):
        """禁用默書模式中的所有按鈕"""
        try:
            # 禁用所有可能的按鈕
            for btn_name in ['play_button', 'replay_one_button', 'replay_two_button', 'restart_button']:
                if hasattr(self, btn_name) and getattr(self, btn_name).winfo_exists():
                    getattr(self, btn_name).configure(state="disabled")
            print("已禁用所有按鈕")
        except Exception as e:
            print(f"禁用按鈕時出錯: {str(e)}")

    def enable_all_buttons(self):
        """根據當前狀態啟用適當的按鈕"""
        try:
            # 先恢復主要播放按鈕
            if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                self.play_button.configure(state="normal", text="播放下一句", fg_color="#4CAF50")

            # 然後是重新開始按鈕
            if hasattr(self, 'restart_button') and self.restart_button.winfo_exists():
                self.restart_button.configure(state="normal")

            # 根據當前句子位置更新重播按鈕
            self.update_replay_buttons()

            print("已恢復按鈕狀態")
        except Exception as e:
            print(f"恢復按鈕時出錯: {str(e)}")

    def force_stop_all_audio(self):
        """強制停止所有音頻播放"""
        try:
            print("強制停止所有音頻...")

            # 停止 pygame 播放
            try:
                pygame.mixer.stop()
                pygame.mixer.music.stop()
                print("已停止 pygame 播放")
            except Exception as e:
                print(f"停止 pygame 時出錯: {str(e)}")

            # 停止 pyttsx3 引擎
            try:
                if hasattr(self, 'engine'):
                    self.engine.stop()
                    print("已停止 pyttsx3 引擎")
            except Exception as e:
                print(f"停止 pyttsx3 時出錯: {str(e)}")

            # 嘗試結束任何語音播放的執行緒
            try:
                if hasattr(self, 'speech_thread') and self.speech_thread and self.speech_thread.is_alive():
                    print("等待語音執行緒結束...")
                    # 設置最大等待時間
                    wait_count = 0
                    while self.speech_thread.is_alive() and wait_count < 10:
                        time.sleep(0.1)
                        wait_count += 1

                    if self.speech_thread.is_alive():
                        print("無法正常結束語音執行緒")
                    else:
                        print("語音執行緒已結束")
            except Exception as e:
                print(f"處理語音執行緒時出錯: {str(e)}")

            # 重置播放狀態變數
            self.is_speaking = False
            self.is_dictation_playing = False

            print("強制停止音頻完成")
            return True
        except Exception as e:
            print(f"強制停止音頻時出錯: {str(e)}")
            return False

    def show_restart_success_message(self):
        """顯示重新開始成功的消息"""
        try:
            # 创建自定义消息窗口
            info_window = ctk.CTkToplevel(self.dictation_window)
            info_window.title("重新開始")
            info_window.geometry("300x150")
            info_window.resizable(False, False)

            # 确保消息窗口置顶
            info_window.attributes('-topmost', True)

            # 计算居中位置
            window_x = self.dictation_window.winfo_rootx() + (self.dictation_window.winfo_width() // 2) - 150
            window_y = self.dictation_window.winfo_rooty() + (self.dictation_window.winfo_height() // 2) - 75
            info_window.geometry(f"+{window_x}+{window_y}")

            # 添加消息和按钮
            message_frame = ctk.CTkFrame(info_window)
            message_frame.pack(fill="both", expand=True, padx=20, pady=20)

            message_label = ctk.CTkLabel(
                message_frame,
                text="已重置至第一句，並已重置音頻系統\n請點擊播放按鈕開始",
                font=("Arial", 14),
                wraplength=250
            )
            message_label.pack(pady=15)

            ok_button = ctk.CTkButton(
                message_frame,
                text="確定",
                command=info_window.destroy,
                width=100
            )
            ok_button.pack(pady=10)

            # 强制获取焦点
            info_window.focus_force()
            info_window.grab_set()
        except Exception as e:
            print(f"顯示成功消息時出錯: {str(e)}")

    def handle_home_key(self, event):
        """处理Home键事件 - 重新开始"""
        self.restart_dictation()

    def handle_up_key(self, event):
        """處理上方向鍵事件 - 增加重複次數"""
        current_count = self.dictation_repeat_count_var.get()
        if current_count < 5:  # 最大5次
            new_count = current_count + 1
            self.dictation_repeat_count_var.set(new_count)
            # 【修復】同步更新下拉選單顯示
            if hasattr(self, 'dictation_repeat_count_option') and self.dictation_repeat_count_option.winfo_exists():
                self.dictation_repeat_count_option.set(str(new_count))
            print(f"重複次數增加到: {new_count}")

    def handle_down_key(self, event):
        """處理下方向鍵事件 - 減少重複次數"""
        current_count = self.dictation_repeat_count_var.get()
        if current_count > 1:  # 最小1次
            new_count = current_count - 1
            self.dictation_repeat_count_var.set(new_count)
            # 【修復】同步更新下拉選單顯示
            if hasattr(self, 'dictation_repeat_count_option') and self.dictation_repeat_count_option.winfo_exists():
                self.dictation_repeat_count_option.set(str(new_count))
            print(f"重複次數減少到: {new_count}")

    def handle_space_key(self, event):
        """處理空格鍵事件 - 播放下一句，確保不會在播放中啟動"""
        if not self.is_dictation_playing:
            self.play_next_sentence()
        else:
            print("播放中，忽略空格鍵請求")

    def handle_end_key(self, event):
        """處理end鍵事件 - 重播當前句，確保不會在播放中啟動"""
        if not self.is_dictation_playing and len(self.played_history) >= 1:
            self.replay_previous(1)
        else:
            print("播放中或歷史不足，忽略end鍵請求")

    def handle_backspace_key(self, event):
        """處理退格鍵事件 - 重播上一句，確保不會在播放中啟動"""
        if not self.is_dictation_playing and len(self.played_history) >= 2:
            self.replay_previous(2)
        else:
            print("播放中或歷史不足，忽略Backspace鍵請求")

    def handle_left_key(self, event):
        """處理左方向鍵事件 - 降低語速"""
        current_speed = self.dictation_speed_scale.get()
        new_speed = max(current_speed - 10, 50)  # 最低不低於50
        self.dictation_speed_scale.set(new_speed)
        self.update_dictation_speed_label(new_speed)

    def handle_right_key(self, event):
        """處理右方向鍵事件 - 提高語速"""
        current_speed = self.dictation_speed_scale.get()
        new_speed = min(current_speed + 10, 300)  # 最高不超過300
        self.dictation_speed_scale.set(new_speed)
        self.update_dictation_speed_label(new_speed)

    def handle_escape_key(self, event):
        """處理Esc鍵事件 - 結束默書"""
        self.end_dictation()

    def cancel_auto_play(self):
        """取消任何待執行的自動播放計時器"""
        # 取消倒數計時器
        if hasattr(self, 'countdown_timer_id') and self.countdown_timer_id:
            self.root.after_cancel(self.countdown_timer_id)
            self.countdown_timer_id = None

        # 取消自動播放計時器
        if hasattr(self, 'auto_play_timer_id') and self.auto_play_timer_id:
            self.root.after_cancel(self.auto_play_timer_id)
            self.auto_play_timer_id = None

        # 清除倒數標籤
        if hasattr(self, 'countdown_label') and self.countdown_label.winfo_exists():
            self.countdown_label.configure(text="")

    def play_next_sentence(self):
        """播放下一句，但檢查是否剛剛執行過停止操作"""
        try:
            # 檢查是否剛剛執行了停止操作
            if hasattr(self, 'recently_stopped') and self.recently_stopped:
                print("剛剛執行過停止操作，略過播放請求")
                return

            # 取消任何待執行的自動播放
            if hasattr(self, 'cancel_auto_play'):
                self.cancel_auto_play()

            # 無條件禁用所有播放相關按鈕 - 確保每次點擊都執行
            self.disable_all_playback_buttons()

            # 停止正在播放的內容 - 無論是否已在播放
            self.stop_speaking()

            # 給系統一些時間釋放資源
            time.sleep(0.2)

            # 檢查是否已到最後一句
            if self.current_sentence_index >= len(self.dictation_sentences):
                # 創建一個置頂的訊息視窗，並添加內容
                info_window = ctk.CTkToplevel(self.dictation_window)
                info_window.title("完成")
                info_window.geometry("400x200")
                info_window.resizable(False, False)

                # 確保訊息視窗置頂
                info_window.attributes('-topmost', True)

                # 計算置中位置
                window_x = self.dictation_window.winfo_rootx() + (self.dictation_window.winfo_width() // 2) - 200
                window_y = self.dictation_window.winfo_rooty() + (self.dictation_window.winfo_height() // 2) - 100
                info_window.geometry(f"+{window_x}+{window_y}")

                # 創建框架
                frame = ctk.CTkFrame(info_window)
                frame.pack(fill="both", expand=True, padx=20, pady=20)

                # 添加訊息
                message_label = ctk.CTkLabel(
                    frame,
                    text="恭喜！默書已完成。",
                    font=("Arial", 18, "bold")
                )
                message_label.pack(pady=15)

                # 添加一些統計信息
                stats_text = f"總共完成了 {len(self.dictation_sentences)} 個句子。"
                stats_label = ctk.CTkLabel(
                    frame,
                    text=stats_text,
                    font=("Arial", 14)
                )
                stats_label.pack(pady=10)

                # 按鈕框架
                btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
                btn_frame.pack(pady=15)

                # 記錄當前語音設置 - 新增部分
                current_language = self.language_var.get()
                current_voice_id = None

                if current_language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                    current_voice_id = self.mandarin_voice_var.get()
                elif current_language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                    current_voice_id = self.cantonese_voice_var.get()
                elif current_language == "en" and hasattr(self, 'english_voice_var'):
                    current_voice_id = self.english_voice_var.get()

                print(f"完成視窗語音設置: 語言={current_language}, 語音ID={current_voice_id}")
                # 檢查是否為 gTTS 語音
                was_using_gtts = current_voice_id and current_voice_id.startswith("gtts_")
                print(f"是否使用 gTTS 語音: {was_using_gtts}")

                # 關閉提示窗並啟用重新開始按鈕的函數 - 修改版
                def close_and_enable_restart():
                    info_window.destroy()

                    # 禁用所有播放按鈕，除了"重新開始"按鈕
                    if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                        self.play_button.configure(text="已完成", fg_color="#9E9E9E", state="disabled")

                    if hasattr(self, 'replay_one_button') and self.replay_one_button.winfo_exists():
                        self.replay_one_button.configure(state="disabled")

                    if hasattr(self, 'replay_two_button') and self.replay_two_button.winfo_exists():
                        self.replay_two_button.configure(state="disabled")

                    # 禁用停止播放按鈕 - 新增部分
                    if hasattr(self, 'dictation_stop_button') and self.dictation_stop_button.winfo_exists():
                        self.dictation_stop_button.configure(state="disabled")
                        print("已禁用停止播放按鈕")

                    # 確保啟用「重新開始」按鈕
                    if hasattr(self, 'restart_button') and self.restart_button.winfo_exists():
                        self.restart_button.configure(state="normal")

                    # 保存語音設置到全局變量，供"重新開始"按鈕使用
                    self.last_completion_language = current_language
                    self.last_completion_voice_id = current_voice_id
                    self.was_using_gtts_at_completion = was_using_gtts
                    print(
                        f"已保存默書完成時的語音設置，語言={current_language}, 語音ID={current_voice_id}, 是否gTTS={was_using_gtts}")

                # 確認按鈕
                confirm_btn = ctk.CTkButton(
                    btn_frame,
                    text="確定",
                    command=close_and_enable_restart,
                    width=100,
                    fg_color="#4CAF50",
                    hover_color="#3d8b40"
                )
                confirm_btn.pack(side="left", padx=10)

                # 再來一次按鈕
                restart_btn = ctk.CTkButton(
                    btn_frame,
                    text="再來一次",
                    command=lambda: (info_window.destroy(), self.restart_dictation()),
                    width=100,
                    fg_color="#2196F3",
                    hover_color="#1976D2"
                )
                restart_btn.pack(side="left", padx=10)

                # 設置強制焦點
                info_window.focus_force()
                info_window.grab_set()

                # 添加Enter鍵綁定
                info_window.bind("<Return>", lambda event: close_and_enable_restart())

                return

            # 獲取當前句子
            sentence = self.dictation_sentences[self.current_sentence_index]

            # 記錄到播放歷史
            self.played_history.append(self.current_sentence_index)

            # 更新進度顯示
            try:
                # 檢查標籤是否還在
                if hasattr(self, 'progress_label') and self.progress_label.winfo_exists():
                    self.progress_label.configure(
                        text=f"進度: {self.current_sentence_index + 1}/{len(self.dictation_sentences)}")

                # 更新輸入框的值（如果存在）
                if hasattr(self, 'start_sentence_var'):
                    self.start_sentence_var.set(str(self.current_sentence_index + 1))

            except Exception as e:
                print(f"更新進度標籤時出錯 (忽略): {str(e)}")

            # 獲取默書模式的語速
            speed = self.dictation_speed_scale.get() / 100.0

            # 開始播放
            self.is_dictation_playing = True

            # 更新按鈕狀態 - 確保按鈕顯示為禁用狀態
            try:
                # 檢查按鈕是否還在
                if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                    self.play_button.configure(text="播放中...", fg_color="#FFA500", state="disabled")
            except Exception as e:
                print(f"更新播放按鈕時出錯 (忽略): {str(e)}")

            print(f"開始在默書模式播放句子: '{sentence}'")

            # 前進到下一句
            self.current_sentence_index += 1

            # 檢查是否是最後一句
            is_last = self.current_sentence_index >= len(self.dictation_sentences)

            # 在新線程中播放當前句子，使用自定義語速
            self.speech_thread = threading.Thread(
                target=lambda: self.speak_sentence_for_dictation(sentence, speed))
            self.speech_thread.daemon = True
            self.speech_thread.start()

            # 如果是最後一句，設置按鈕為已完成
            if is_last:
                try:
                    if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                        self.root.after(500, lambda: self.play_button.configure(text="已完成", fg_color="#9E9E9E")
                        if hasattr(self, 'play_button') and self.play_button.winfo_exists() else None)
                except Exception as e:
                    print(f"更新完成按鈕時出錯 (忽略): {str(e)}")

        except Exception as e:
            print(f"播放下一句時出錯: {str(e)}")
            traceback.print_exc()
            self.is_dictation_playing = False
            try:
                if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                    self.play_button.configure(text="播放下一句", fg_color="#4CAF50", state="normal")
            except:
                pass

    # 修改 speak_sentence_for_dictation 方法，確保只處理一次文本

    # 首先，修改 speak_sentence_for_dictation 方法
    def speak_sentence_for_dictation(self, sentence, speed):
        try:
            # 在播放開始時禁用按鈕
            self.disable_all_playback_buttons()

            # 確保停止按鈕保持啟用
            if hasattr(self, 'dictation_stop_button') and self.dictation_stop_button.winfo_exists():
                self.dictation_stop_button.configure(state="normal")

            # 获取重复设置
            repeat_count = self.dictation_repeat_count_var.get()
            repeat_delay = self.dictation_repeat_delay_var.get()

            # 檢查調試輸出 - 列出所有相關變量
            print(f"播放句子: '{sentence}'，重複 {repeat_count} 次，間隔 {repeat_delay} 秒")
            print(f"主程序讀標點設置: {self.read_punctuation.get() if hasattr(self, 'read_punctuation') else 'N/A'}")
            print(
                f"默書模式讀標點設置: {self.dictation_read_punctuation.get() if hasattr(self, 'dictation_read_punctuation') else 'N/A'}")

            # 已播放次數計數
            played_count = 0

            # 標記播放狀態
            self.is_dictation_playing = True

            # 獲取語言和語音信息
            language = self.language_var.get()

            # 關鍵：暫時保存主程序的標點設定
            if hasattr(self, 'read_punctuation'):
                main_punctuation_state = self.read_punctuation.get()
                # 重要：暫時將主程序的標點設定設為 False，確保不會干擾
                self.read_punctuation.set(False)
                print(f"暫時覆蓋主程序標點設置為 False")

            # 使用默書模式的標點設定
            should_read_punctuation = False
            if hasattr(self, 'dictation_read_punctuation'):
                should_read_punctuation = self.dictation_read_punctuation.get()
                print(f"使用默書模式標點設置: {should_read_punctuation}")

            # 根據默書模式的設置處理標點
            if should_read_punctuation:
                processed_text = self.clean_punctuation_for_dictation(sentence, language)
                print(f"處理後的文本: {processed_text}，語速: {speed}, 語言: {language}")
            else:
                processed_text = sentence
                print(f"使用原始文本: {processed_text}，語速: {speed}, 語言: {language}")

            # 循环播放指定次数
            try:
                while self.is_dictation_playing and played_count < repeat_count:
                    # 更新按钮文本
                    try:
                        if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                            current_count = played_count + 1
                            play_info = f"播放中... ({current_count}/{repeat_count})"
                            self.play_button.configure(text=play_info)
                    except Exception as e:
                        print(f"更新按鈕文本時出錯 (忽略): {str(e)}")

                    # 播放處理後的文本 - 使用自定義方法而不是 speak_text_with_speed
                    self.speak_text_for_dictation(processed_text, speed, should_read_punctuation)

                    # 增加已播放次数
                    played_count += 1

                    # 如果已经播放完所有次数，退出循环
                    if played_count >= repeat_count:
                        print(f"已完成全部 {repeat_count} 次播放")
                        break

                    # 检查是否已停止播放
                    if not self.is_dictation_playing:
                        print("播放已停止，取消重複")
                        break

                    # 等待指定时间后再进行下一次播放
                    print(f"等待 {repeat_delay} 秒後進行第 {played_count + 1} 次播放...")

                    # 分段等待，每0.1秒检查一次状态，便于响应停止命令
                    remaining_time = repeat_delay
                    while remaining_time > 0 and self.is_dictation_playing:
                        time.sleep(0.1)  # 每次等待0.1秒
                        remaining_time -= 0.1
                        try:
                            self.root.update()  # 保持UI响应
                        except Exception as e:
                            print(f"更新UI時出錯 (忽略): {str(e)}")
                            break
            finally:
                # 恢復主程序的標點設定
                if hasattr(self, 'read_punctuation') and 'main_punctuation_state' in locals():
                    self.read_punctuation.set(main_punctuation_state)
                    print(f"恢復主程序標點設置為 {main_punctuation_state}")

        except Exception as e:
            print(f"重複播放句子時出錯: {str(e)}")
            traceback.print_exc()
        finally:
            # 无论成功与否，最终都要重置播放状态
            self.is_dictation_playing = False

            # 尝试使按钮可用
            try:
                if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                    self.play_button.configure(text="播放下一句", fg_color="#4CAF50", state="normal")

                    self.enable_playback_buttons()

                    # 檢查是否啟用了自動播放下一句
                    if hasattr(self, 'auto_play_next_var') and self.auto_play_next_var.get():
                        # 獲取延遲時間
                        delay_seconds = self.auto_play_delay_var.get() * 1000  # 轉換為毫秒

                        # 當前句子是否是最後一句
                        is_last_sentence = self.current_sentence_index >= len(self.dictation_sentences)

                        if not is_last_sentence:
                            print(f"設置自動播放下一句，延遲 {delay_seconds / 1000} 秒")

                            # 開始倒數計時
                            self.start_countdown(self.auto_play_delay_var.get())

                            # 儲存計時器ID，以便後續可以取消
                            if not hasattr(self, 'auto_play_timer_id'):
                                self.auto_play_timer_id = None

                            # 使用after設置延遲執行，並儲存計時器ID
                            self.auto_play_timer_id = self.root.after(delay_seconds, self.play_next_sentence)
            except Exception as btn_e:
                print(f"重置按鈕時出錯 (忽略): {str(btn_e)}")

    # 新增一個專門為默書模式設計的朗讀方法，避免使用主程序的邏輯
    def speak_text_for_dictation(self, text, speed, read_punctuation):
        """專門為默書模式設計的文本朗讀方法，不受主程序標點設置影響"""
        try:
            print(f"默書專用朗讀: '{text}'，速度: {speed}，讀標點: {read_punctuation}")

            # 獲取當前選擇的語言
            language = self.language_var.get()
            voice_id = None

            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                voice_id = self.mandarin_voice_var.get()
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                voice_id = self.cantonese_voice_var.get()
            elif language == "en" and hasattr(self, 'english_voice_var'):
                voice_id = self.english_voice_var.get()

            # 檢查是否選擇了在線語音選項
            if voice_id and voice_id.startswith("gtts_"):
                print("使用gTTS在線語音")
                self.use_gtts(text, language)
                return

            # 【修復】每次朗讀前重新創建引擎，確保 Tracy/Tammy 等語音正常工作
            try:
                if hasattr(self, 'engine') and self.engine:
                    try:
                        self.engine.stop()
                    except:
                        pass
                # 強制創建新引擎
                self.engine = pyttsx3.init()
                print("已重新創建語音引擎")
            except Exception as e:
                print(f"重新創建引擎時出錯: {str(e)}")
                # 如果創建失敗，嘗試使用 gTTS
                self.use_gtts(text, language)
                return

            # 設置語音和語速
            self.engine.setProperty('voice', voice_id)
            voice_name = self.all_voices.get(voice_id, {}).get("name", "未知語音")
            print(f"使用語音: {voice_name} (ID: {voice_id})")

            # 設置語速
            self.engine.setProperty('rate', int(150 * speed))

            # 使用runAndWait方式朗讀文本
            self.engine.say(text)
            print("引擎朗讀中...")
            self.engine.runAndWait()
            print("成功使用語音引擎朗讀文本")
            return True
        except Exception as e:
            print(f"默書專用朗讀時出錯: {str(e)}")
            traceback.print_exc()

            # 嘗試使用gTTS
            try:
                print("嘗試使用gTTS作為備用...")
                self.use_gtts(text, language)
                return True
            except Exception as fallback_e:
                print(f"gTTS備用也失敗: {str(fallback_e)}")
            return False

    # 全新的標點符號處理方法，乾淨簡潔
    def clean_punctuation_for_dictation(self, text, language):
        """简洁的标点符号处理方法，只替换标点，不添加额外停顿"""

        # 根据语言选择标点符号名称
        if language.startswith("zh"):
            # 中文标点符号名称
            punctuation_names = {
                '.': '句號',
                '。': '句號',
                ',': '逗號',
                '，': '逗號',
                '?': '問號',
                '？': '問號',
                '!': '感嘆號',
                '！': '感嘆號',
                ':': '冒號',
                '：': '冒號',
                ';': '分號',
                '；': '分號',
                '-': '連接號',
                '"': '雙引號',
                '"': '雙引號',
                '"': '雙引號',
                "'": '單引號',
                ''': '單引號',
                ''': '單引號',
                '(': '左括號',
                ')': '右括號',
                '（': '左括號',
                '）': '右括號',
                '[': '左方括號',
                ']': '右方括號',
                '<': '小於號',
                '>': '大於號',
                '/': '斜線',
                '、': '頓號',
                '「': '開引號',
                '」': '刪引號',
                '^': '下一段'
            }
        else:
            # 英文标点符号名称
            punctuation_names = {
                '.': 'fullstop',
                ',': 'comma',
                '?': 'question mark',
                '!': 'exclamation mark',
                ':': 'colon',
                ';': 'semicolon',
                '-': 'Hyphen',
                '"': 'quote',
                "'": 'apostrophe',
                '(': 'open parenthesis',
                ')': 'close parenthesis',
                '[': 'open bracket',
                ']': 'close bracket',
                '<': 'less than',
                '>': 'greater than',
                '/': 'slash',
                '^': 'Next Paragraph'
            }

        # 只替换标点符号，不添加额外内容
        result = ""
        for char in text:
            if char in punctuation_names:
                # 直接替换标点为其名称
                result += " " + punctuation_names[char] + " "
            else:
                result += char

        return result

    def start_countdown(self, seconds):
        """開始倒數計時"""
        # 儲存計時器ID，以便後續可以取消
        if not hasattr(self, 'countdown_timer_id'):
            self.countdown_timer_id = None

        if seconds <= 0:
            # 重置倒數標籤
            if hasattr(self, 'countdown_label') and self.countdown_label.winfo_exists():
                self.countdown_label.configure(text="")
            return

        # 更新標籤文字
        if hasattr(self, 'countdown_label') and self.countdown_label.winfo_exists():
            self.countdown_label.configure(text=f"(將在 {seconds} 秒後播放下一句)")

        # 一秒後繼續倒數
        self.countdown_timer_id = self.root.after(1000, lambda: self.start_countdown(seconds - 1))

    def update_replay_buttons(self):
        """更新重播按鈕的狀態"""
        # 當前句子索引（0 表示第一句，1 表示第二句，依此類推）
        current_idx = self.current_sentence_index - 1

        # 更新「重播」按鈕 - 可以重播當前句（只要已設置了起始句子）
        if current_idx >= 0:
            self.replay_one_button.configure(state="normal")
        else:
            self.replay_one_button.configure(state="disabled")

        # 更新「上一句」按鈕 - 當前不是第一句時才能回到上一句
        if current_idx > 0:  # 大於0表示至少是第二句
            self.replay_two_button.configure(state="normal")
        else:
            self.replay_two_button.configure(state="disabled")

    def replay_previous(self, steps_back):
        """跳到上一句，並防止連續快速點擊"""
        try:
            # 如果正在播放，先停止
            if self.is_dictation_playing:
                self.stop_speaking()

            # 禁用所有播放相關按鈕
            self.disable_all_playback_buttons()

            # 如果正在播放，先停止
            if self.is_dictation_playing:
                self.stop_speaking()

            # 禁用所有播放相關按鈕，防止連續點擊
            self.disable_all_playback_buttons()

            # 計算要跳轉的句子索引（基於當前句子索引）
            current_idx = self.current_sentence_index - 1  # 當前播放的句子索引

            # 確定目標索引
            if steps_back == 1:  # 重播當前句
                target_idx = current_idx
            else:  # 跳到前一句
                target_idx = max(0, current_idx - 1)  # 只減1，確保不小於0

            # 設置目標句子為當前句子
            self.current_sentence_index = target_idx + 1  # +1 因為下一次播放會使用這個值

            # 記錄到播放歷史
            self.played_history.append(target_idx)

            # 獲取要播放的句子
            replay_sentence = self.dictation_sentences[target_idx]

            # 更新進度顯示
            self.progress_label.configure(text=f"進度: {target_idx + 1}/{len(self.dictation_sentences)}")

            # 更新輸入框的值
            if hasattr(self, 'start_sentence_var'):
                self.start_sentence_var.set(str(target_idx + 1))

            # 開始播放
            self.is_dictation_playing = True
            self.play_button.configure(text="播放中...", fg_color="#FFA500", state="disabled")

            # 獲取默書模式的語速
            speed = self.dictation_speed_scale.get() / 100.0

            # 在新線程中播放
            self.speech_thread = threading.Thread(
                target=lambda: self.speak_sentence_for_dictation(replay_sentence, speed))
            self.speech_thread.daemon = True
            self.speech_thread.start()

            # 設置一個標記，當語音播放完成後重新啟用按鈕
            self.root.after(100, self.check_speech_finished)
        except Exception as e:
            print(f"跳轉到上一句時出錯: {str(e)}")
            traceback.print_exc()
            # 出錯時恢復按鈕
            self.enable_playback_buttons()

    def disable_all_playback_buttons(self):
        """禁用所有播放相關按鈕，包括重新開始按鈕"""
        try:
            # 禁用主要播放按鈕
            if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                self.play_button.configure(state="disabled")

            # 禁用重播按鈕
            if hasattr(self, 'replay_one_button') and self.replay_one_button.winfo_exists():
                self.replay_one_button.configure(state="disabled")

            # 禁用上一句按鈕
            if hasattr(self, 'replay_two_button') and self.replay_two_button.winfo_exists():
                self.replay_two_button.configure(state="disabled")

            # 禁用重新開始按鈕 - 新增這一行
            if hasattr(self, 'restart_button') and self.restart_button.winfo_exists():
                self.restart_button.configure(state="disabled")

            print("已禁用所有播放按鈕，防止連續操作")
        except Exception as e:
            print(f"禁用按鈕時出錯 (忽略): {str(e)}")

    def enable_playback_buttons(self):
        """根據當前狀態重新啟用播放按鈕，包括重新開始按鈕"""
        try:
            # 先啟用主要播放按鈕
            if hasattr(self, 'play_button') and self.play_button.winfo_exists():
                self.play_button.configure(state="normal", text="播放下一句", fg_color="#4CAF50")

            # 根據當前句子位置適當地啟用或禁用其他按鈕
            self.update_replay_buttons()

            # 啟用重新開始按鈕 - 新增這一行
            if hasattr(self, 'restart_button') and self.restart_button.winfo_exists():
                self.restart_button.configure(state="normal")

            print("已恢復播放按鈕狀態")
        except Exception as e:
            print(f"恢復按鈕時出錯 (忽略): {str(e)}")

    def delayed_update_buttons(self):
        """延遲更新按鈕狀態，給音頻系統足夠處理時間"""
        # 檢查是否仍在播放
        if self.is_dictation_playing:
            # 如果仍在播放，稍後再檢查
            self.root.after(500, self.delayed_update_buttons)
        else:
            # 播放結束後才更新按鈕狀態
            self.update_replay_buttons()

    def check_speech_finished(self):
        """檢查語音是否播放完成"""
        try:
            if not self.is_dictation_playing:
                # 語音已停止，重新啟用按鈕
                self.enable_playback_buttons()
            else:
                # 繼續檢查
                if hasattr(self, 'root') and self.root.winfo_exists():
                    self.root.after(500, self.check_speech_finished)
        except Exception as e:
            print(f"檢查語音完成狀態時出錯 (忽略): {str(e)}")

    def end_dictation(self):
        """結束默書模式"""
        try:
            print("結束默書模式...")
            # 確保停止朗讀
            self.stop_speaking()

            # 重要：在默書模式結束前，記住原始語音設置
            original_language = self.language_var.get()
            original_voice_id = None

            if original_language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                original_voice_id = self.mandarin_voice_var.get()
            elif original_language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                original_voice_id = self.cantonese_voice_var.get()
            elif original_language == "en" and hasattr(self, 'english_voice_var'):
                original_voice_id = self.english_voice_var.get()

            print(f"當前語言: {original_language}, 當前語音ID: {original_voice_id}")

            # 檢查是否為 gTTS 語音
            was_using_gtts = original_voice_id and original_voice_id.startswith("gtts_")
            print(f"是否使用 gTTS 語音: {was_using_gtts}")

            # 強制停止所有音頻
            self.force_stop_all_audio()

            # 重置音頻系統
            self.reset_audio_system()

            # 關閉默書視窗
            if hasattr(self, 'dictation_window') and self.dictation_window:
                self.dictation_window.destroy()

            # 恢復主視窗
            self.root.deiconify()
            self.root.attributes('-topmost', True)  # 確保視窗顯示在最上層
            self.root.attributes('-topmost', False)  # 然後關閉置頂
            self.root.focus_force()  # 強制獲取焦點

            # 如果原本使用的是 gTTS 語音，確保恢復它
            if was_using_gtts:
                # 首先確保重新加載所有 gTTS 選項
                self.add_gtts_fallback_options()
                self.rename_gtts_options()

                # 設置語言回到原來的語言
                self.language_var.set(original_language)

                # 特別處理英文 gTTS 選項
                if original_language == "en" and original_voice_id == "gtts_en":
                    # 確保英文 gTTS 選項存在
                    found = False
                    for voice in self.voice_categories["en"]:
                        if voice["id"] == "gtts_en":
                            found = True
                            break

                    if not found:
                        # 如果沒有找到，手動添加
                        self.voice_categories["en"].append({
                            "id": "gtts_en",
                            "name": "gTTS Online (英文)",
                            "display_name": "Alyssa (英文)",
                            "is_online": True
                        })
                        print("手動添加 gTTS 英文選項 (恢復過程)")

                    # 設置英文語音變數
                    self.english_voice_var.set("gtts_en")

                # 更新下拉選單
                self.update_voice_dropdown()

                # 延遲一點時間後檢查並確認選擇
                self.root.after(300, lambda: self.confirm_gtts_selection(original_language, original_voice_id))

            print("默書模式已完全結束")
        except Exception as e:
            print(f"結束默書模式時出錯: {str(e)}")
            traceback.print_exc()
            # 確保主視窗被恢復
            self.root.deiconify()

    # 添加一個新方法，以確保 gTTS 語音選擇被正確設置
    def confirm_gtts_selection(self, language, voice_id):
        """確認 gTTS 語音選擇是否正確"""
        try:
            print(f"確認 gTTS 語音選擇: 語言={language}, 語音ID={voice_id}")

            if not voice_id or not voice_id.startswith("gtts_"):
                return

            # 獲取當前選擇的語音
            current_voice_id = None
            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                current_voice_id = self.mandarin_voice_var.get()
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                current_voice_id = self.cantonese_voice_var.get()
            elif language == "en" and hasattr(self, 'english_voice_var'):
                current_voice_id = self.english_voice_var.get()

            print(f"當前選擇的語音ID: {current_voice_id}, 目標語音ID: {voice_id}")

            # 如果不匹配，強制設置
            if current_voice_id != voice_id:
                if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                    self.mandarin_voice_var.set(voice_id)
                elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                    self.cantonese_voice_var.set(voice_id)
                elif language == "en" and hasattr(self, 'english_voice_var'):
                    self.english_voice_var.set(voice_id)

                print(f"已強制設置語音ID為: {voice_id}")

            # 更新下拉選單顯示
            self.update_voice_dropdown()

            # 獲取對應的顯示名稱
            display_name = None
            for voice in self.voice_categories[language]:
                if voice["id"] == voice_id:
                    display_name = voice.get("display_name", voice.get("name", "未命名語音"))
                    break

            # 檢查下拉選單顯示
            if display_name and hasattr(self, 'voice_dropdown'):
                current_display = self.voice_dropdown.get()
                print(f"下拉選單顯示: {current_display}, 應該顯示: {display_name}")

                if current_display != display_name:
                    self.voice_dropdown.set(display_name)
                    print(f"已修正下拉選單顯示為: {display_name}")

            # 執行一次非語音測試，檢查是否可以正確識別 gTTS 語音
            should_be_gtts = self.check_if_current_voice_is_gtts()
            print(f"當前選擇的語音是否為 gTTS: {should_be_gtts}")

        except Exception as e:
            print(f"確認 gTTS 語音選擇時出錯: {str(e)}")
            traceback.print_exc()

    # 添加一個輔助方法，檢查當前選擇的語音是否為 gTTS
    def check_if_current_voice_is_gtts(self):
        """檢查當前選擇的語音是否為 gTTS"""
        try:
            language = self.language_var.get()
            voice_id = None

            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                voice_id = self.mandarin_voice_var.get()
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                voice_id = self.cantonese_voice_var.get()
            elif language == "en" and hasattr(self, 'english_voice_var'):
                voice_id = self.english_voice_var.get()

            return voice_id and voice_id.startswith("gtts_")
        except Exception as e:
            print(f"檢查語音類型時出錯: {str(e)}")
            return False

    # 添加一個新方法來恢復gTTS選擇
    def restore_gtts_selection(self, language, voice_id):
        """在UI完全更新後恢復gTTS選擇"""
        try:
            print(f"嘗試恢復gTTS選擇: 語言={language}, 語音ID={voice_id}")

            # 確保相應的語音變數被設置
            if language == "zh-CN" and hasattr(self, 'mandarin_voice_var'):
                self.mandarin_voice_var.set(voice_id)
            elif language == "zh-HK" and hasattr(self, 'cantonese_voice_var'):
                self.cantonese_voice_var.set(voice_id)
            elif language == "en" and hasattr(self, 'english_voice_var'):
                self.english_voice_var.set(voice_id)

            # 再次更新下拉選單
            self.update_voice_dropdown()

            # 檢查正確的語音是否顯示在下拉選單中
            # 找到對應的顯示名稱
            display_name = None
            for voice in self.voice_categories.get(language, []):
                if voice["id"] == voice_id:
                    display_name = voice.get("display_name")
                    break

            if display_name and hasattr(self, 'voice_dropdown'):
                # 檢查下拉選單當前顯示的值
                current_display = self.voice_dropdown.get()
                print(f"下拉選單當前顯示: {current_display}, 目標顯示: {display_name}")

                # 如果不匹配，直接設置
                if current_display != display_name:
                    self.voice_dropdown.set(display_name)
                    print(f"已手動更正下拉選單顯示為: {display_name}")

            # 進行一次測試，驗證是否可以使用gTTS
            if voice_id and voice_id.startswith("gtts_"):
                # 為避免自動彈出視窗，只在控制台輸出測試結果
                print("gTTS語音設置已恢復，你可以使用「測試」按鈕確認功能")
        except Exception as e:
            print(f"恢復gTTS選擇時出錯 (忽略): {str(e)}")
            traceback.print_exc()

    def add_text_context_menu(self):
        """為文字框添加右鍵選單功能"""
        # 獲取底層的 tkinter 文字元件
        if hasattr(self.text_box, '_textbox'):
            text_widget = self.text_box._textbox
        else:
            text_widget = self.text_box

        # 創建右鍵選單
        self.text_context_menu = tk.Menu(self.root, tearoff=0)
        self.text_context_menu.add_command(label="剪切", command=lambda: text_widget.event_generate("<<Cut>>"))
        self.text_context_menu.add_command(label="複製", command=lambda: text_widget.event_generate("<<Copy>>"))
        self.text_context_menu.add_command(label="貼上", command=lambda: text_widget.event_generate("<<Paste>>"))
        self.text_context_menu.add_separator()
        self.text_context_menu.add_command(label="全選", command=lambda: self.select_all_text(text_widget))

        # 綁定右鍵事件
        text_widget.bind("<Button-3>", self.show_text_context_menu)

    def show_text_context_menu(self, event):
        """顯示右鍵選單"""
        self.text_context_menu.post(event.x_root, event.y_root)

    def select_all_text(self, text_widget):
        """全選文字"""
        text_widget.tag_add("sel", "1.0", "end")
        return "break"

    def cut_text(self):
        """剪切選中的文字"""
        self.text_box.event_generate("<<Cut>>")

    def copy_text(self):
        """複製選中的文字"""
        self.text_box.event_generate("<<Copy>>")

    def paste_text(self):
        """貼上文字"""
        self.text_box.event_generate("<<Paste>>")

    def perform_ocr_online(self, image_path, language='chs'):
        """使用 OCR.space 在線 OCR 服務識別圖片中的文字

        參數:
            image_path: 圖片檔案路徑
            language: OCR 語言，預設 'chs' 表示簡體中文

        返回:
            識別出的文字
        """
        try:
            # 檢查檔案是否存在
            if not os.path.exists(image_path):
                messagebox.showerror("錯誤", f"找不到圖片檔案: {image_path}")
                return ""

            # OCR.space API 的 URL
            api_url = "https://api.ocr.space/parse/image"

            # API Key - 使用免費的 API key
            api_key = "K81027590888957"  # 可以替換為您自己的 API key

            # 修正語言映射 - OCR.space 實際接受的語言代碼
            lang_mapping = {
                'chs': 'chs',  # 簡體中文
                'cht': 'cht',  # 繁體中文
                'eng': 'eng',  # 英文
                'jpn': 'jpn',  # 日文
                'kor': 'kor',  # 韓文
                'fra': 'fre',  # 法文
                'spa': 'spa',  # 西班牙文
                'por': 'por',  # 葡萄牙文
                'deu': 'ger',  # 德文
                'ita': 'ita',  # 義大利文
            }

            # 將程式內部語言代碼轉換為 OCR.space 支持的語言代碼
            ocr_language = lang_mapping.get(language, 'cht')  # 預設繁體中文

            # 準備文件上傳
            with open(image_path, 'rb') as f:
                # 設置請求參數
                payload = {
                    'apikey': api_key,
                    'language': ocr_language,
                    'OCREngine': '2',  # 使用更準確的 OCR 引擎
                    'scale': 'true',  # 自動縮放圖片
                    'isTable': 'false'  # 不使用表格檢測
                }

                # 添加檔案
                files = {'file': (os.path.basename(image_path), f)}

                # 顯示正在處理的信息
                self.text_box.delete("0.0", "end")
                self.text_box.insert("0.0", "正在使用 OCR.space 在線服務進行文字識別，請稍候...")
                self.root.update()

                # 發送 POST 請求
                response = requests.post(api_url, files=files, data=payload)
                print(f"API Response Status: {response.status_code}")
                print(f"API Response Headers: {response.headers}")
                print(f"API Response Content: {response.text[:500]}...")

                # 顯示響應內容用於調試
                print(f"OCR.space API 響應: {response.text[:200]}...")

                # 檢查請求是否成功
                if response.status_code == 200:
                    result = response.json()

                    # 檢查 OCR 是否成功
                    if result.get('IsErroredOnProcessing') == False:
                        # 提取識別出的文字
                        parsed_text = ""
                        if 'ParsedResults' in result and len(result['ParsedResults']) > 0:
                            for parsed_result in result['ParsedResults']:
                                parsed_text += parsed_result.get('ParsedText', '')

                            print(f"OCR.space 成功識別文字，長度: {len(parsed_text)}")
                            return parsed_text
                        else:
                            messagebox.showwarning("警告", "OCR.space 沒有返回任何文字")
                            return ""
                    else:
                        # 錯誤處理改進
                        if 'ErrorMessage' in result and result['ErrorMessage']:
                            error_message = result['ErrorMessage'][0] if isinstance(result['ErrorMessage'], list) else \
                                result['ErrorMessage']
                        else:
                            error_message = "未知錯誤"

                        # 顯示詳細錯誤
                        messagebox.showerror("OCR 錯誤", f"OCR.space 處理失敗: {error_message}")
                        print(f"OCR.space 完整錯誤: {result}")
                        return ""
                else:
                    messagebox.showerror("網絡錯誤", f"請求 OCR.space 失敗: HTTP {response.status_code}")
                    return ""


        except Exception as e:

            import traceback

            error_message = traceback.format_exc()

            print(f"完整錯誤追蹤: {error_message}")

            messagebox.showerror("錯誤", f"OCR.space 處理過程中發生錯誤: {str(e)}\n\n請查看控制台以獲取詳細信息。")

            return ""


def main():
    """程式入口點"""
    try:
        # 設置 CTk 全局外觀
        ctk.set_appearance_mode("dark")  # 自動跟隨系統設置

        # 創建主視窗
        root = ctk.CTk()
        app = DictationApp(root)

        # 設置程式關閉時的處理
        def on_closing():
            try:
                # 先停止所有朗讀
                app.is_speaking = False

                if hasattr(app, 'speech_thread') and app.speech_thread and app.speech_thread.is_alive():
                    print("等待朗讀線程結束...")
                    # 最多等待1秒
                    for _ in range(10):
                        if not app.speech_thread.is_alive():
                            break
                        time.sleep(0.1)

                if hasattr(app, 'engine'):
                    try:
                        app.engine.stop()
                    except:
                        pass

                if pygame.mixer.get_init():
                    try:
                        pygame.mixer.music.stop()
                    except:
                        pass

                try:
                    pygame.quit()
                except:
                    pass

                # 強制終止所有可能的朗讀處理
                try:
                    import os
                    import signal
                    os.kill(os.getpid(), signal.SIGTERM)
                except:
                    pass
            finally:
                # 強制銷毀窗口
                root.destroy()

        root.protocol("WM_DELETE_WINDOW", on_closing)
        root.mainloop()
    except Exception as e:
        print(f"程式運行時發生錯誤: {str(e)}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    try:
        # 設置顯示更多調試信息
        import logging

        logging.basicConfig(level=logging.INFO,
                            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

        main()
    except Exception as e:
        print(f"啟動時發生嚴重錯誤: {str(e)}")
        import traceback

        traceback.print_exc()