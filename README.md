# Universal Media Downloader (`LoadFreeHub`)

ระบบดาวน์โหลดสื่อแบบสากล (Modular Plugin-Based Media Acquisition System) ประกอบด้วย **Desktop App (Python + CustomTkinter)** และ **Google Chrome Extension (`Universal Media Detector`)** ที่ทำงานเชื่อมโยงกันแบบเรียลไทม์

---

## 1. สถาปัตยกรรมและหลักการทำงาน (System Architecture)

ระบบถูกออกแบบตามหลัก **Modular Plugin-Based Extractor** เพื่อแยกส่วนการตรวจสอบความปลอดภัย การจำแนกประเภทสื่อ การดึงข้อมูล และการจัดการข้อผิดพลาดออกจากกันอย่างชัดเจน:

```text
[URL Input / Chrome Extension]
        │
        ▼
1. Security & Validation (core/security.py)
   - ตรวจสอบรูปแบบ URL (http/https)
   - ป้องกัน SSRF (บล็อก localhost, Private/Reserved IP)
   - ทำความสะอาดชื่อไฟล์ป้องกัน Path Traversal
        │
        ▼
2. URL & Content Detector (detectors/url_detector.py)
   - จำแนกประเภทสื่อ: direct | stream (.m3u8/.mpd) | platform
        │
        ▼
3. Extractor Manager (extractors/)
   ├── DirectExtractor (HTTP/HTTPS Direct Media)
   └── YtDlpExtractor (yt-dlp + FFmpeg, H.264/AAC MP4, Embedded Fallback)
        │
        ▼
4. Download Engine & Retry Manager (engines/)
   - Exponential Backoff + Jitter เฉพาะ Error ชั่วคราว (E005, E006, E009, E010)
   - Smart Queue, Batch Processing, Auto-Organize (Music / Videos)
        │
        ▼
5. Storage & History (app.py, core/file_ops.py)
   - บันทึกประวัติลง history.json, Inline Rename, Safe Delete (Recycle Bin)
```

---

## 2. โครงสร้างโปรเจกต์ (Project Structure)

```text
vdownload/
├── app.py                     # Desktop GUI (Light Mode) + Local HTTP Bridge (127.0.0.1:8765)
├── downloader.py              # Facade เชื่อมต่อ GUI กับ DownloadEngine
├── requirements.txt           # Python dependencies
├── USER_GUIDE.md / .html      # คู่มือการใช้งานสำหรับผู้ใช้
├── assets/                    # ไอคอนและโลโก้แอป (logo.png, logo.ico)
├── core/
│   ├── exceptions.py          # โครงสร้าง Error Code มาตรฐาน (E001–E012)
│   ├── security.py            # SSRF Protection & Filename Sanitization
│   └── file_ops.py            # Windows Recycle Bin (SHFileOperationW) & Temp Cleanup
├── detectors/
│   └── url_detector.py        # จำแนกประเภท URL (direct, stream, platform)
├── extractors/
│   ├── base.py                # Abstract BaseExtractor & DownloadOptions
│   ├── direct.py              # Direct HTTP/HTTPS downloader
│   └── ytdlp_extractor.py     # yt-dlp + FFmpeg extractor (รองรับ Trim, Rate Limit, Subtitles)
├── engines/
│   ├── download_engine.py     # ตัวประสานงานหลัก (Single, Batch, Auto-Organize)
│   ├── retry_manager.py       # Retry แบบ Exponential Backoff + Jitter
│   └── estimator.py           # สกัด sub-URL อัจฉริยะและประเมินขนาด/เวลาดาวน์โหลด
└── chrome-extension/          # Chrome Extension (Manifest V3)
    ├── manifest.json
    ├── background.js          # Network Sniffing (webRequest) + HLS Resolution Parser + Context Menu
    ├── popup.html / .css / .js
    └── icons/
```

---

## 3. ความสามารถหลัก (Key Features)

### Desktop App (`LoadFreeHub`)
- **Single & Batch (Multi-URL)**: รองรับการวางลิงก์หลายลิงก์ต่อกันโดยไม่มีช่องว่าง ระบบจะสกัดและตัดตัวซ้ำให้อัตโนมัติ
- **Format & Resolution**: เลือกบันทึกเป็น `MP4`, `MKV`, `WEBM` หรือแยกเสียง `MP3` พร้อมเลือกความละเอียดสูงสุดได้ถึง `4K (2160p)`
- **Smart Controls**:
  - **Custom Filename & Inline Rename**: ตั้งชื่อตามต้นฉบับหรือแก้ไขชื่อไฟล์ได้ทันทีในรายการ
  - **Auto-Organize**: แยกโฟลเดอร์ `Music/` และ `Videos/` อัตโนมัติ
  - **Trim & Speed Limit**: ตัดช่วงเวลาที่ต้องการ (`Start–End`) และจำกัดความเร็วอินเทอร์เน็ต
  - **Clipboard Watcher & Smart Queue**: ดักจับลิงก์จากการ Copy อัตโนมัติ และต่อคิวดาวน์โหลดได้ต่อเนื่อง
  - **Safe Delete & Temp Cleanup**: ลบไฟล์ลง Windows Recycle Bin และเคลียร์ไฟล์ชั่วคราวเมื่อกด Cancel

### Chrome Extension (`Universal Media Detector`)
- ตรวจจับสื่อจาก Network Traffic (`webRequest`) และ DOM (`<video>`, `<source>`, `blob:`)
- แสดง **ชื่อเรื่อง, ประเภทไฟล์, ความละเอียด HLS และขนาดไฟล์**
- เชื่อมต่อกับ Desktop App ผ่าน `http://127.0.0.1:8765` กด **Send to App** / **Send All** หรือคลิกขวา (**Context Menu**) เพื่อส่งลิงก์ไปดาวน์โหลดได้ทันที

---

## 4. รหัสข้อผิดพลาด (Error Codes)

| รหัส | ความหมาย | Retry อัตโนมัติ |
| :--- | :--- | :---: |
| `E001` | Invalid URL | - |
| `E002` | Unsupported URL | - |
| `E003` | Authentication Required | - |
| `E004` | Access Denied / Blocked Private IP | - |
| `E005` | Network Timeout | ✓ |
| `E006` | Rate Limited (HTTP 429) | ✓ |
| `E007` | Content Not Found (HTTP 404) | - |
| `E008` | Extractor Failed | - |
| `E009` | Download Interrupted | ✓ |
| `E010` | File Corrupted | ✓ |
| `E011` | Storage Error | - |
| `E012` | Unsupported Format | - |

---

## 5. การติดตั้งและรันใช้งาน

### รันจากซอร์สโค้ด
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

### สร้างไฟล์ `.exe` (`LoadFreeHub.exe`)
```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm --onefile --windowed --name LoadFreeHub --icon assets/logo.ico --add-data "assets/logo.ico;assets" --collect-all customtkinter --collect-all yt_dlp app.py
```

### ติดตั้ง Chrome Extension
1. เปิด `chrome://extensions/` และเปิด **Developer mode**
2. กด **Load unpacked** แล้วเลือกโฟลเดอร์ `chrome-extension/`
