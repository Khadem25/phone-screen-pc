# PC Screen on Phone 🖥️→📱

Turn any Windows PC into a remote-controlled machine from your phone's browser.
**No app to install on the phone. No cloud account. No open ports.**
Everything runs from a single Python file on your own computer.

> اردو میں سمجھنے کے لیے نیچے **اردو گائیڈ** دیکھیں۔

![Phone remote controlling a Windows PC](screenshot.png)

*A phone browser controlling a Windows PC — live screen, mouse/keyboard, Urdu buttons.*

---

## What it can do

| Area | Features |
|---|---|
| **Screen** | Live screen view (MJPEG), tap / drag / double-tap as mouse, pinch zoom, scroll wheel, multi-monitor picker |
| **Keyboard** | Type into the PC, special keys (Enter/Esc/Tab/arrows), custom shortcut buttons, floating keyboard that you can drag anywhere |
| **Sound** | Stream PC sound to the phone, phone mic → PC speakers, phone mic → virtual mic (VB-Cable) |
| **Volume** | System volume slider + mute |
| **Windows** | List open windows and bring any of them to the front |
| **Clipboard** | Read the PC clipboard, clipboard history (last 8 items), paste on the PC, send text from phone |
| **Files** | Browse PC folders, download files to the phone, upload files from the phone, search files by name, quick buttons for Downloads / Desktop / Documents / Pictures |
| **Apps** | Launch apps (add your own exe paths), favourite apps row |
| **Macros** | Record typing/keys/clicks and replay with one tap |
| **Power** | Monitor off/on, lock, sleep, restart, shutdown |
| **Recording** | Screen recording to `recordings/*.mp4`, downloadable |
| **OCR** | Read the text on the PC screen (needs a free Google AI Studio key), and translate it |
| **Health** | CPU, RAM, free disk, battery, uptime, foreground window |
| **Security** | Password login (cookie based), the page and every API are protected |
| **UI** | Dark/light theme, fully in Urdu labels, phone-first layout |

## Requirements

* **Windows 10/11** on the PC
* **Python 3.10+**
* **FFmpeg** on `PATH` — required for screen capture: `winget install Gyan.FFmpeg` or download from ffmpeg.org
* Optional: `pip install pycaw comtypes` → system volume slider
* Optional: [Tailscale](https://tailscale.com/download) → reach the PC from anywhere safely
* Optional: VB-Cable → use the phone as a real microphone on the PC
* Optional: a Google AI Studio API key in `GOOGLE_API_KEY` → OCR + translate

## Quick start (Windows)

1. Download or clone this repo.
2. Double-click **`start.bat`**.
   It installs the optional packages, starts the server and prints the addresses.
3. On the phone open: `http://<PC-IP>:8089/`
4. Type the password — default **`1234`**.

**Tray icon (no taskbar window).** `run.bat` (and `start.bat`) start
`tray.py` through `pythonw.exe`, so nothing sits on the taskbar. A small blue
monitor icon appears in the Windows notification area (under the `^` chevron
at first — drag it onto the taskbar if you want it always visible). Click it to
open the control page on the PC; right-click for *Open control page*,
*Copy phone link*, *Show links* and *Quit PC Screen*.
To start it automatically with Windows, put a shortcut to
`venv-audio\Scripts\pythonw.exe tray.py` in `shell:startup`.

Change the password before you use this on any network:

```bat
set PCSCREEN_PASSWORD=my-strong-password
python pc_screen.py
```

or set it permanently in `start.bat`.

## Reach it from outside your home (safe way)

Do **not** forward port 8089 (or 5555!) on your router. Use Tailscale instead:

1. Install Tailscale on the PC and log in.
2. Install Tailscale on the phone, log in with the **same** account.
3. Open `http://<tailscale-ip-of-pc>:8089/` on the phone.

Both devices get a private `100.x.x.x` address that only your account can reach.
The server prints this address when it starts.

For the microphone features the browser needs **HTTPS**:
use `https://<tailscale-ip>:8443/` and accept the self-signed certificate once.
Generate the certificate with:

```bat
openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 3650 -subj "/CN=pc-screen"
```

(The server starts the HTTPS listener automatically when `cert.pem` and `key.pem` exist.)

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `PCSCREEN_PASSWORD` | `1234` | Login password |
| `PCSCREEN_PORT` | `8089` | HTTP port |
| `PCSCREEN_TLSPORT` | `8443` | HTTPS port (needs cert.pem/key.pem) |
| `GOOGLE_API_KEY` | – | Enables OCR + translate |

## Files you can edit

* `apps.json` — app name → command (created from defaults on first run)
* `macros.json` — recorded macros
* `uploads/`, `recordings/` — received files and screen recordings (git-ignored)

## Notes & limits

* Windows only — it uses Win32 (SendInput, GDI capture through FFmpeg).
* Run it on the PC **you own**; whoever has the password can fully control that PC.
* Keep the password strong and keep the app on Tailscale/LAN, not on the public internet.
* The microphone/page needs HTTPS; the rest works over plain HTTP.

## اردو گائیڈ

### دوسرے کمپیوٹر + موبائل پر سیٹ اپ (قدم بہ قدم)

یہ ایپ ہر وہ شخص اپنے کمپیوٹر پر چلا سکتا ہے — صرف ایک بار یہ پانچ کام:

**حصہ 1 — اپنے کمپیوٹر پر (جس کی سکرین دیکھنی ہے):**
1. **Python 3** انسٹال کریں: https://www.python.org/downloads/ — انسٹال کے وقت **"Add Python to PATH"** ضرور ٹک کریں۔
2. **FFmpeg** انسٹال کریں (سکرین دکھانے کے لیے ضروری): کمانڈ پرامپٹ میں چلائیں:
   `winget install Gyan.FFmpeg`
   (یا https://www.gyan.dev/ffmpeg/builds/ سے ڈاؤن لوڈ کر کے `C:\ffmpeg` میں رکھیں اور اس کا `bin` فولڈر PATH میں شامل کریں۔)
3. اس ریپو کا **Code ▸ Download ZIP** دبائیں، ڈاؤن لوڈ ہونے پر ZIP نکالیں (مثلاً `C:\pc-screen` میں)۔
4. فولڈر میں **`start.bat`** پر ڈبل کلک کریں۔ یہ خود ضروری پیکیجز لگائے گا، سرور شروع کرے گا، اور ونڈو میں وہ لنک دکھائے گا جو فون پر کھولنا ہے۔ (Windows کا "More info ▸ Run anyway" پیغام آ سکتا ہے — Allow کر دیں۔)
5. پاس ورڈ بدلنے کے لیے `start.bat` کو نوٹ پیڈ میں کھولیں اور `set PCSCREEN_PASSWORD=1234` والی لائن میں اپنا مضبوط پاس ورڈ لکھ دیں۔

**حصہ 2 — اپنے موبائل پر:**
6. موبائل اسی گھر کے Wi-Fi پر رکھیں۔
7. فون کے براؤزر (Chrome) میں کھولیں: `http://<کمپیوٹر کا IP>:8089/` — یہ لنک `start.bat` کی ونڈو میں لکھا آئے گا (مثلاً `http://192.168.100.5:8089/`)۔
8. پاس ورڈ ڈالیں — سکرین آ جائے گی۔

**گھر سے باہر سے بھی دیکھنا ہو تو (محفوظ طریقہ):**
9. کمپیوٹر اور موبائل دونوں پر **Tailscale** انسٹال کریں (https://tailscale.com/download) اور **ایک ہی اکاؤنٹ** سے لاگ ان کریں۔
10. موبائل میں `http://100.x.x.x:8089/` کھولیں (یہ `100.x` والا پتہ Tailscale دیتا ہے)۔
11. **روٹر پر کوئی پورٹ نہ کھولیں** — Tailscale خود محفوظ راستہ بناتا ہے۔

**دوسرے شخص کے لیے:** بس GitHub لنک اُسے بھیج دیں — وہ اپنے کمپیوٹر پر یہی 1–3 کے قدم اٹھائے گا اور اپنے موبائل سے اپنا کمپیوٹر چلائے گا۔


**یہ کیا ہے؟** آپ کا کمپیوٹر ایک سرور بن جاتا ہے اور آپ کے موبائل کا براؤزر اسے دور سے چلا سکتا ہے — سکرین دیکھنا، ماؤس، کی بورڈ، آواز، فائلیں، ایپس، شٹ ڈاؤن، سب کچھ۔ فون پر کوئی ایپ انسٹال نہیں کرنی۔

**کیا چاہیے؟**
1. ونڈوز 10 یا 11 والا کمپیوٹر
2. Python 3 (python.org سے)
3. FFmpeg (سکرین دیکھنے کے لیے) — `winget install Gyan.FFmpeg`
4. (اختیاری) Tailscale — گھر سے باہر استعمال کے لیے

**چلانے کا طریقہ**
1. یہ فولڈر کاپی کریں۔
2. `start.bat` پر ڈبل کلک کریں۔
3. فون پر وہی لنک کھولیں جو ونڈو میں لکھا آئے گا (مثلاً `http://100.x.x.x:8089/`)

**ٹرے آئیکون:** سرور اب پیچھے خاموشی سے چلتا ہے — ٹاسک بار پر کوئی ونڈو نہیں۔ نیچے نوٹیفکیشن ایریا میں `^` (چھوٹا تیر) پر کلک کریں تو **نیلا مانیٹر آئیکون** نظر آئے گا۔ اس پر کلک کریں تو کمپیوٹر پر کنٹرول صفحہ کھل جائے گا، دائیں کلک سے «Copy phone link»، «Show links» یا «Quit PC Screen» ملے گا۔ اگر آئیکون ہمیشہ نظر آنا چاہیے تو اسے `^` والی فہرست سے پکڑ کر ٹاسک بار پر چھوڑ دیں۔ ونڈوز کے ساتھ خود چلانے کے لیے `shell:startup` فولڈر میں `venv-audio\Scripts\pythonw.exe tray.py` کا شارٹ کٹ رکھیں (startup میں پہلے سے موجود ہے)۔
4. پاس ورڈ ڈالیں — پہلے سے `1234` ہے۔ اسے بدلنا ضروری ہے:

```bat
set PCSCREEN_PASSWORD=mera-password
python pc_screen.py
```

**گھر سے باہر:** ہرگز روٹر پر پورٹ نہ کھولیں۔ کمپیوٹر اور فون دونوں پر Tailscale لگائیں، اسی اکاؤنٹ سے لاگ ان کریں، پھر کمپیوٹر کا `100.x.x.x` والا لنک کھولیں۔

**مائیک:** مائیک کے بٹن صرف `https://...:8443/` پر کام کرتے ہیں (اوپر دی گئی کمانڈ سے سرٹیفکیٹ بنائیں)۔

**آواز والا سلائیڈر نہ چلے تو:** `pip install pycaw comtypes` چلائیں۔

**OCR / ترجمہ:** Google AI Studio سے مفت کلید لیں اور `GOOGLE_API_KEY` میں رکھیں۔

## License

MIT — use it, fork it, share it.
