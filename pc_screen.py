"""PC screen -> phone browser. Live screen, mouse, keyboard, media, apps, files,
screen recording, OCR, PC sound -> phone, phone mic -> PC speakers, multi-monitor.
Run: python pc_screen.py
"""
import ctypes, io, json, os, re, socket, subprocess, threading, time, urllib.request, shutil
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

PASSWORD = os.environ.get("PCSCREEN_PASSWORD", "1234")

# Hide console windows of helper processes (ffmpeg etc.) on Windows
NOWIN = 0x08000000 if os.name == "nt" else 0


def check_auth(handler):
    if handler.path.startswith("/login"):
        return True
    return "auth=ok" in handler.headers.get("Cookie", "")


def handle_login(handler):
    q = parse_qs(urlparse(handler.path).query)
    pw = q.get("p", [""])[0]
    handler.send_response(200 if pw == PASSWORD else 401)
    if pw == PASSWORD:
        handler.send_header("Set-Cookie", "auth=ok; Max-Age=31536000; Path=/")
    handler.send_header("Content-Length", "0")
    handler.end_headers()

PORT = int(os.environ.get("PCSCREEN_PORT", "8089"))
TLSPORT = int(os.environ.get("PCSCREEN_TLSPORT", "8443"))
BASE = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE, "uploads")
REC_DIR = os.path.join(BASE, "recordings")
APPS_FILE = os.path.join(BASE, "apps.json")
HOME = os.path.expanduser("~")
AUDIO_PY = os.path.join(BASE, "venv-audio", "Scripts", "python.exe")
AUDIO_SRC = os.path.join(BASE, "audio_src.py")
MIC_PLAY = os.path.join(BASE, "mic_play.py")
AUDIO_DEF = os.path.join(BASE, "audio_default.py")
HERMES_ENV = os.path.join(os.environ.get("LOCALAPPDATA", ""), "hermes", ".env")
for d in (UPLOAD_DIR, REC_DIR):
    os.makedirs(d, exist_ok=True)

QUALITY = {"low": (720, 8, 4), "mid": (960, 7, 6), "high": (1280, 5, 10)}
MACROS_FILE = os.path.join(BASE, "macros.json")
state = {"jpg": None, "quality": "mid", "restart": False, "monitor": 0, "rec": None, "mic": None,
         "mic_bytes": 0, "mic_mode": "", "mac_rec": False, "mac_buf": []}
user32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

DEFAULT_APPS = {"Notepad": "notepad.exe", "Chrome": "chrome.exe", "Calculator": "calc.exe",
                "Explorer": "explorer.exe", "Paint": "mspaint.exe"}

# ---------------- keyboard / mouse ----------------
ULONG_PTR = ctypes.c_ulonglong


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK = {"enter": 0x0D, "backspace": 0x08, "tab": 0x09, "esc": 0x1B, "space": 0x20,
      "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "del": 0x2E,
      "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdn": 0x22,
      "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B}

MEDIA = {"volup": 0xAF, "voldown": 0xAE, "mute": 0xAD,
         "play": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2}


def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(INPUT))


def tap_vk(vk):
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(vk, 0, 2, 0)


def hold_vk(vk, up=False):
    user32.keybd_event(vk, 0, 2 if up else 0, 0)


def type_text(text):
    for ch in text:
        if ch == "\n":
            tap_vk(VK["enter"])
        elif ch == "\t":
            tap_vk(VK["tab"])
        else:
            code = ord(ch)
            d = INPUT(type=1); d.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0)
            u = INPUT(type=1); u.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
            _send(d, u)
            time.sleep(0.006)


def press_key(spec):
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        return
    *mods, main = parts
    modvks = [VK[m] for m in mods if m in VK]
    for vk in modvks:
        hold_vk(vk, up=False); time.sleep(0.03)
    if main in VK:
        tap_vk(VK[main])
    elif len(main) == 1:
        type_text(main)
    time.sleep(0.04)
    for vk in reversed(modvks):
        hold_vk(vk, up=True); time.sleep(0.03)


def fg_title():
    h = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 2)
    user32.GetWindowTextW(h, buf, n + 2)
    return buf.value or "?"


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
JUNK_WINS = {"Program Manager", "Windows Input Experience", "Default IME", "MSCTFIME UI",
             "Settings", "پروگرام منیجر"}


def get_windows():
    wins = []
    sub = {0: ""}

    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 2)
        user32.GetWindowTextW(hwnd, buf, n + 2)
        t = buf.value.strip()
        if not t or t in JUNK_WINS or t in sub.values() or (t.lower().endswith(".exe")):

            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        sub[int(pid.value)] = t
        wins.append({"t": t, "hwnd": int(hwnd)})
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return wins[:80]


def switch_to_window(hwnd):
    try:
        hwnd = int(hwnd)
        if not user32.IsWindow(hwnd):
            return False
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False

# ---------------- clipboard ----------------
GMEM_MOVEABLE = 0x0002
CF_UNICODETEXT = 13
k32.GlobalAlloc.restype = ctypes.c_void_p
k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalLock.argtypes = [ctypes.c_void_p]
k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
user32.SetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
user32.GetClipboardData.restype = ctypes.c_void_p
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.OpenClipboard.argtypes = [ctypes.c_void_p]

clip_hist = []
_last_clip = [""]


def _open_clip():
    for _ in range(12):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.04)
    return False


def set_clipboard(text):
    data = text.encode("utf-16-le") + b"\x00\x00"
    h = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        return False
    ptr = k32.GlobalLock(h)
    ctypes.memmove(ptr, data, len(data))
    k32.GlobalUnlock(h)
    if not _open_clip():
        return False
    user32.EmptyClipboard()
    user32.SetClipboardData(CF_UNICODETEXT, h)
    user32.CloseClipboard()
    return True


def get_clipboard():
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return ""
    if not _open_clip():
        return ""
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        ptr = k32.GlobalLock(h)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            k32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def paste_text(text):
    if not text:
        return
    if not set_clipboard(text):
        type_text(text)
        return
    time.sleep(0.05)
    press_key("ctrl+v")


def clip_watch():
    while True:
        try:
            t = get_clipboard()
            if t and t != _last_clip[0] and len(t) < 20000:
                _last_clip[0] = t
                if t not in clip_hist:
                    clip_hist.insert(0, t)
                    del clip_hist[8:]
        except Exception:
            pass
        time.sleep(1.5)


# ---------------- monitors ----------------
class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


def monitors():
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)
    def cb(hmon, hdc, lprc, data):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        r = mi.rcMonitor
        out.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                    "primary": bool(mi.dwFlags & 1)})
        return True

    user32.EnumDisplayMonitors(None, None, cb, 0)
    out.sort(key=lambda m: (m["x"], m["y"]))
    for i, m in enumerate(out):
        m["i"] = i
    return out


# ---------------- capture ----------------
def vf_string(width, qv=None):
    parts = []
    mon = state.get("monitor", 0)
    mons = monitors()
    if mon and mon < len(mons):
        m = mons[mon]
        parts.append(f"crop={m['w']}:{m['h']}:{m['x']}:{m['y']}")
    if width:
        parts.append(f"scale={width}:-2")
    return ",".join(parts)


def grab_jpeg(width=0, qv=3):
    vf = vf_string(width)
    cmd = ["ffmpeg", "-loglevel", "error", "-f", "gdigrab", "-i", "desktop", "-frames:v", "1"]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-q:v", str(qv), "-f", "mjpeg", "pipe:1"]
    return subprocess.run(cmd, capture_output=True, timeout=45, creationflags=NOWIN).stdout


def capture_loop():
    proc = None
    cur = None
    buf = b""
    while True:
        q = state["quality"]
        mon = state.get("monitor", 0)
        key = (q, mon)
        if proc is None or cur != key or state["restart"]:
            state["restart"] = False
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass
            width, qv, fps = QUALITY.get(q, QUALITY["mid"])
            vf = vf_string(width)
            cmd = ["ffmpeg", "-loglevel", "error", "-f", "gdigrab", "-framerate", str(fps), "-i", "desktop"]
            if vf:
                cmd += ["-vf", vf]
            cmd += ["-q:v", str(qv), "-f", "mjpeg", "pipe:1"]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=0, creationflags=NOWIN)
            cur = key
            buf = b""
        try:
            chunk = proc.stdout.read(4096)
            if not chunk:
                proc = None
                time.sleep(1)
                continue
            buf += chunk
            while True:
                start = buf.find(b"\xff\xd8")
                end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                if start < 0 or end < 0:
                    buf = buf[-2 << 20:]
                    break
                state["jpg"] = buf[start:end + 2]
                buf = buf[end + 2:]
        except Exception:
            proc = None
            time.sleep(1)


# ---------------- stats ----------------
class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class FILETIME(ctypes.Structure):
    _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]


_prev_cpu = [None]


def cpu_percent():
    idle, kern, user = FILETIME(), FILETIME(), FILETIME()
    k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))

    def ft(f):
        return (f.hi << 32) | f.lo
    cur = (ft(idle), ft(kern), ft(user))
    if _prev_cpu[0] is None:
        _prev_cpu[0] = cur
        return 0.0
    pi, pk, pu = _prev_cpu[0]
    di, dk, du = cur[0] - pi, cur[1] - pk, cur[2] - pu
    _prev_cpu[0] = cur
    total = dk + du
    if total <= 0:
        return 0.0
    return round(100.0 * (total - di) / total, 1)


# ---------------- volume (pycaw) ----------------
_vol_cache = [None, 0.0]


def _vol_iface():
    if _vol_cache[0] is not None:
        return _vol_cache[0]
    try:
        import comtypes
        try:
            comtypes.CoInitialize()
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities
        dev = AudioUtilities.GetSpeakers()
        if hasattr(dev, "EndpointVolume"):
            iface = dev.EndpointVolume
        else:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioEndpointVolume
            iface = cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None),
                         POINTER(IAudioEndpointVolume))
        _vol_cache[0] = iface
        return iface
    except Exception as e:
        print("vol err", e)
        return None


def vol_state():
    v = _vol_iface()
    if v is None:
        return {"v": 0, "mute": False, "ok": False}
    try:
        return {"v": round(v.GetMasterVolumeLevelScalar() * 100), "mute": bool(v.GetMute()), "ok": True}
    except Exception:
        return {"v": 0, "mute": False, "ok": False}


def vol_set(pct):
    v = _vol_iface()
    if v is None:
        return False
    try:
        pct = max(0, min(100, float(pct)))
        v.SetMasterVolumeLevelScalar(pct / 100.0, None)
        return True
    except Exception:
        return False


def vol_mute_toggle():
    v = _vol_iface()
    if v is None:
        return False
    try:
        v.SetMute(0 if v.GetMute() else 1, None)
        return True
    except Exception:
        return False


def stats():
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    k32.GlobalMemoryStatusEx(ctypes.byref(m))
    sps = wintypes.DWORD(0)
    user32.GetSystemPowerStatus(ctypes.byref(sps)) if hasattr(user32, "GetSystemPowerStatus") else None
    batt = ""
    try:
        class PS(ctypes.Structure):
            _fields_ = [("ACLineStatus", wintypes.BYTE), ("BatteryFlag", wintypes.BYTE),
                        ("BatteryLifePercent", wintypes.BYTE), ("Reserved1", wintypes.BYTE),
                        ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]
        ps = PS()
        if k32.GetSystemPowerStatus(ctypes.byref(ps)) and ps.BatteryLifePercent <= 100:
            batt = f"{ps.BatteryLifePercent}%" + (" ⚡" if ps.ACLineStatus == 1 else "")
    except Exception:
        pass
    try:
        du = shutil.disk_usage("C:\\")
        disk = f"{du.free // (1 << 30)}GB free"
    except Exception:
        disk = ""
    up = k32.GetTickCount64() // 1000
    return {"cpu": cpu_percent(), "ram": m.dwMemoryLoad,
            "ram_free_gb": round(m.ullAvailPhys / (1 << 30), 1), "disk": disk,
            "batt": batt, "uptime_h": round(up / 3600, 1), "fg": fg_title()}


# ---------------- audio / ocr / files / power ----------------
def addresses():
    out = {"tailscale": "", "lan": ""}
    try:
        for line in subprocess.run(["ipconfig"], capture_output=True, text=True, timeout=10, creationflags=NOWIN).stdout.splitlines():
            s = line.strip()
            if s.startswith("IPv4"):
                ip = s.split(":")[-1].strip()
                if ip.startswith("100."):
                    out["tailscale"] = ip
                elif ip.startswith(("192.168.", "10.", "172.")):
                    out["lan"] = ip
    except Exception:
        pass
    return out


def google_key():
    k = os.environ.get("GOOGLE_API_KEY", "")
    if k:
        return k
    try:
        for line in open(HERMES_ENV, encoding="utf-8", errors="ignore"):
            if line.strip().startswith("GOOGLE_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


OCR_PROMPT = ("Extract ALL readable text from this screenshot, keeping the original reading order. "
              "Preserve Urdu, Arabic, English, numbers exactly. Do not describe the image, "
              "do not add any commentary. Output only the text.")


def ocr_text(jpg_bytes):
    import base64
    key = google_key()
    if not key:
        return "", "کلید نہیں ملی"
    body = json.dumps({"contents": [{"parts": [
        {"text": OCR_PROMPT},
        {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpg_bytes).decode()}}]}]}
    ).encode()
    err = ""
    for model in ("gemini-3.1-flash-lite", "gemini-2.5-flash"):
        try:
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
                data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.load(r)
            parts = d["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts), ""
        except Exception as e:
            err = str(e)
    return "", err


def safe_path(rel):
    rel = (rel or "").replace("\\", "/").strip("/")
    root = os.path.normpath(HOME)
    target = os.path.normpath(os.path.join(root, rel))
    if not (target == root or target.startswith(root + os.sep)):
        return None
    return target


def list_dir(rel):
    target = safe_path(rel)
    if not target or not os.path.isdir(target):
        return None
    items = []
    try:
        with os.scandir(target) as it:
            for e in it:
                if e.name.startswith("."):
                    continue
                try:
                    if e.is_dir():
                        items.append({"n": e.name, "d": 1})
                    else:
                        items.append({"n": e.name, "d": 0, "s": e.stat().st_size})
                except Exception:
                    pass
    except PermissionError:
        return None
    items.sort(key=lambda x: (-x["d"], x["n"].lower()))
    return {"path": rel.replace("\\", "/").strip("/"), "items": items[:400]}


def search_files(q, limit=60):
    q = (q or "").lower().strip()
    if len(q) < 2:
        return []
    root = os.path.normpath(HOME)
    hits = []
    skip = {"node_modules", ".git", "AppData", ".gradle", ".android", "build", ".dart_tool",
            "venv", "venv-audio", "site-packages", "cache", "Cache"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
        if dirpath.count(os.sep) - root.count(os.sep) > 4:
            dirnames[:] = []
        for f in filenames:
            if q in f.lower():
                p = os.path.join(dirpath, f)
                try:
                    hits.append({"n": f, "p": os.path.relpath(p, root).replace("\\", "/"),
                                 "s": os.path.getsize(p)})
                except Exception:
                    pass
                if len(hits) >= limit:
                    return hits
    return hits


def load_apps():
    try:
        return json.load(open(APPS_FILE, encoding="utf-8"))
    except Exception:
        return dict(DEFAULT_APPS)


def save_apps(d):
    try:
        json.dump(d, open(APPS_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass


def launch(name):
    apps = load_apps()
    cmd = apps.get(name)
    if not cmd:
        return False
    try:
        subprocess.Popen(cmd, shell=True, cwd=HOME)
        mac_log({"t": "launch", "v": name})
        return True
    except Exception:
        return False


# ---------------- macros ----------------
def load_macros():
    try:
        d = json.load(open(MACROS_FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_macros(d):
    try:
        json.dump(d, open(MACROS_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass


def mac_log(step):
    if not state.get("mac_rec"):
        return
    buf = state["mac_buf"]
    buf.append(step)
    del buf[:max(0, len(buf) - 200)]


def mac_run(name):
    steps = load_macros().get(name) or []
    for s in steps:
        t = s.get("t")
        try:
            if t == "type":
                paste_text(s.get("v", ""))
            elif t == "key":
                press_key(s.get("v", ""))
            elif t == "click":
                qd = {"x": [str(s.get("x", 0))], "y": [str(s.get("y", 0))], "t": ["down"]}
                do_input(qd)
                time.sleep(0.05)
                qd["t"] = ["up"]
                do_input(qd)
            elif t == "media":
                if s.get("v") in MEDIA:
                    tap_vk(MEDIA[s["v"]])
            elif t == "launch":
                launch(s.get("v", ""))
        except Exception:
            pass
        time.sleep(float(s.get("w", 0.4)))
    return len(steps)


SC_MONITORPOWER = 0xF170
WM_SYSCOMMAND = 0x0112


def monitor_power(on):
    try:
        if on:
            user32.SetCursorPos(5, 5)
            user32.mouse_event(0x0001, 1, 0, 0, 0)
            return True
        user32.SendMessageW(0xFFFF, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
        return True
    except Exception:
        return False


def power(t):
    try:
        if t == "lock":
            user32.LockWorkStation()
        elif t == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        elif t == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "5", "/c", "Restart from phone"])
        elif t == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "5", "/c", "Shutdown from phone"])
        elif t == "cancel":
            subprocess.Popen(["shutdown", "/a"])
        elif t == "monitoroff":
            return monitor_power(False)
        elif t == "monitoron":
            return monitor_power(True)
        return True
    except Exception:
        return False


# ---------------- recording ----------------
def rec_start():
    if state["rec"]:
        return True
    path = os.path.join(REC_DIR, time.strftime("rec-%Y%m%d-%H%M%S.mp4"))
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "gdigrab", "-framerate", "12",
           "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
    state["rec"] = {"proc": p, "path": path, "t": time.time()}
    return True


def rec_stop():
    r = state["rec"]
    if not r:
        return None
    state["rec"] = None
    try:
        r["proc"].stdin.write(b"q")
        r["proc"].stdin.flush()
        r["proc"].wait(timeout=8)
    except Exception:
        try:
            r["proc"].kill()
        except Exception:
            pass
    time.sleep(0.5)
    return os.path.basename(r["path"]) if os.path.isfile(r["path"]) else None


# ---------------- phone mic -> PC speakers ----------------
def audio_default(mode, sub=""):
    """get current default playback name, or set it by substring."""
    try:
        if mode == "get":
            r = subprocess.run([AUDIO_PY, AUDIO_DEF, "get"], capture_output=True, text=True, timeout=25, creationflags=NOWIN)
            return r.stdout.strip()
        r = subprocess.run([AUDIO_PY, AUDIO_DEF, "set", sub], capture_output=True, text=True, timeout=25, creationflags=NOWIN)
        return r.stdout.strip()
    except Exception:
        return ""


def mic_start(rate, out="speakers"):
    mic_stop()
    if not (os.path.isfile(AUDIO_PY) and os.path.isfile(MIC_PLAY)):
        return False
    dev = ""
    if out == "cable":
        # In VB-Cable mode the cable only receives audio when it is the default
        # playback device, so switch it and keep the old one for restoring.
        state["audio_prev"] = audio_default("get")
        audio_default("set", "CABLE Input")
        dev = ""  # play to default (= CABLE Input)
    p = subprocess.Popen([AUDIO_PY, MIC_PLAY, str(rate), dev], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0, creationflags=NOWIN)
    state["mic"] = p
    state["mic_mode"] = out
    state["mic_bytes"] = 0
    return True


def mic_push(data):
    p = state["mic"]
    if not p:
        return False
    try:
        p.stdin.write(data)
        p.stdin.flush()
        return True
    except Exception:
        mic_stop()
        return False


def mic_stop():
    p = state["mic"]
    state["mic"] = None
    state["mic_mode"] = ""
    prev = state.pop("audio_prev", None)
    if prev:
        audio_default("set", prev)
    if p:
        try:
            p.stdin.close()
        except Exception:
            pass
        try:
            p.kill()
        except Exception:
            pass


PAGE = r"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1,user-scalable=no">
<title>PC Screen</title><style>
html,body{margin:0;background:#000;color:#0f0;font:13px sans-serif;overscroll-behavior:none;height:100%;height:100dvh}
#wrap{position:fixed;inset:0 0 196px 0;overflow:auto;display:flex;align-items:center;justify-content:center;background:#000}
img{max-width:100%;max-height:100%;touch-action:none;user-select:none;-webkit-user-drag:none}
#hud{position:fixed;top:0;left:6px;right:6px;font-size:11px;opacity:.8;z-index:5;pointer-events:none;
 white-space:nowrap;overflow:hidden;text-overflow:ellipsis;background:rgba(0,0,0,.5);padding:2px 4px;border-radius:4px}
#status-dot{width:10px;height:10px;border-radius:50%;background:#0f0;display:inline-block;margin-right:5px}
#bar{position:fixed;bottom:0;left:0;right:0;height:196px;background:#111;
 display:flex;flex-direction:column;gap:5px;padding:5px;box-sizing:border-box}
.row{display:flex;gap:6px;overflow-x:auto;padding-bottom:1px}
button,select,label.file{background:#222;color:#0f0;border:1px solid #0a0;border-radius:8px;
 padding:7px 10px;font-size:14px;flex:0 0 auto;white-space:nowrap}
#kb{flex:1;background:#000;color:#0f0;border:1px solid #0a0;border-radius:8px;
 padding:7px;font-size:16px;min-height:32px;resize:none}
.modal{position:fixed;inset:6px;background:#080808;border:1px solid #0a0;border-radius:10px;
 padding:10px;display:none;flex-direction:column;gap:8px;z-index:30;font-size:14px;overflow:auto}
.modal textarea{flex:1;background:#000;color:#0f0;border:1px solid #0a0;border-radius:8px;padding:8px;font-size:14px}
#flist,#moregrid{display:flex;flex-direction:column;gap:6px;overflow:auto}
#flist a,#flist div{color:#0f0;text-decoration:none;padding:6px;border-bottom:1px solid #033;display:block}
#moregrid button{text-align:right;padding:10px}
label.file input{display:none}
body.light,body.light #wrap{background:#f4f4f4;color:#123}
body.light #bar{background:#e6e6e6}
body.light button,body.light select,body.light label.file{background:#fff;color:#084;border-color:#0a0}
body.light .modal{background:#fafafa;color:#123}
body.light .modal textarea,body.light #kb{background:#fff;color:#123}
body.light #flist a,body.light #flist div{color:#064;border-color:#ccc}
body.light #hud{background:rgba(255,255,255,.85);color:#064}
#fkb{position:fixed;left:6px;right:6px;bottom:210px;background:#111e;border:1px solid #0a0;
 border-radius:10px;padding:6px;display:none;flex-direction:column;gap:6px;z-index:40;
 box-shadow:0 6px 20px #000a}
body.light #fkb{background:#ffffffe6}
#fkbdrag{cursor:move;text-align:center;font-size:13px;opacity:.75;user-select:none;padding:2px}
#fkbta{width:100%;box-sizing:border-box;background:#000;color:#0f0;border:1px solid #0a0;
 border-radius:8px;padding:7px;font-size:16px;min-height:44px;resize:none}
body.light #fkbta{background:#fff;color:#123}
</style></head><body>
<div id=wrap><img id=scr alt=""></div>
<div id=hud><span id=status-dot></span> PC Screen <span id=health style="float:left;font-size:11px;opacity:.85"></span></div>
<div id=bar>
 <div class=row>
  <button data-k=enter>⏎</button><button data-k=backspace>⌫</button>
  <button data-k=tab>Tab</button><button data-k=esc>Esc</button>
  <button data-k=left>←</button><button data-k=up>↑</button>
  <button data-k=down>↓</button><button data-k=right>→</button>
  <button data-k=alt+tab>Alt+Tab</button><button data-k=win>Win</button>
  <button data-k=ctrl+v>Paste</button><button data-k=ctrl+c>Copy</button>
  <button data-k=ctrl+a>SelAll</button><button data-k=ctrl+s>Ctrl+S</button>
  <button data-k=ctrl+z>Ctrl+Z</button><button data-k=ctrl+f>Ctrl+F</button>
  <button data-k=ctrl+shift+v>Paste Plain</button>
  <button id=addkey>+ شارٹ کٹ</button>
  <span id=extra style="display:contents"></span>
 </div>
 <div class=row>
  <select id=q><option value=low>کم ڈیٹا</option><option value=mid selected>درمیانہ</option><option value=high>تیز</option></select>
  <button id=clip>PC کلپ بورڈ</button>
  <label class=file>فائل بھیجیں<input type=file id=up></label>
  <button id=shot>سکرین شاٹ</button>
  <button id=ocr>متن پڑھیں</button>
  <button id=audio>🔊 آواز</button>
  <button id=files>📁 PC فائلیں</button>
  <button id=zoom>🔍</button>
  <button id=themebtn>🌗 تھیم</button>
  <button id=fkbbtn>⌨ تیرتا کی بورڈ</button>
  <button id=more>⋯ زیادہ</button>
 </div>
 <div id=favs class=row></div>
 <textarea id=kb placeholder="یہاں ٹیپ کریں — فون کا کی بورڈ کھلے گا، یا مائیک دبا کر بولیں"></textarea>
 </div>

<div id=loginmodal style="position:fixed;inset:0;background:#000;display:flex;flex-direction:column;justify-content:center;align-items:center;z-index:999">
 <input type=password id=pw placeholder="پاسورڈ" style="padding:10px;font-size:20px;border-radius:8px">
 <button onclick="fetch('/login?p='+document.getElementById('pw').value).then(r=>{if(r.ok)location.reload()})" style="margin-top:10px;padding:10px 20px">لاگ ان</button>
</div>
<div id=fkb>
 <div id=fkbdrag>⠿ پکڑ کر کھینچیں — تیرتا کی بورڈ</div>
 <textarea id=fkbta placeholder="یہاں لکھیں…"></textarea>
 <div class=row>
  <button id=fkbsend>بھیجیں</button>
  <button data-k="enter">⏎</button><button data-k="tab">Tab</button>
  <button data-k="backspace">⌫</button><button data-k="esc">Esc</button>
  <button id=fkbclose>بند</button>
 </div>
</div>

<div class=modal id=clipbox><div>کمپیوٹر کا کلپ بورڈ:</div>
 <div id=cliph></div>
 <textarea id=cliptxt></textarea>
 <div class=row>
 <button id=pushclip>فون سے بھیجیں</button>
 <button onclick="document.getElementById('clipbox').style.display='none'">بند کریں</button>
 <button id=selclip>سب منتخب</button></div></div>

<div class=modal id=winsbox><div>کھلی ایپس (دبانے پر سامنے آ جائے گی):</div>
 <div id=winslist></div>
 <div class=row><button id=winsrefresh>🔄</button>
 <button onclick="document.getElementById('winsbox').style.display='none'">بند کریں</button></div></div>

<div class=modal id=custbox><div>میرے بٹن:</div>
 <div id=custgrid class=row></div>
 <div class=row><button id=custadd>+ نیا بٹن</button>
 <button onclick="document.getElementById('custbox').style.display='none'">بند کریں</button></div></div>

<div class=modal id=ocrbox><div>اسکرین کا متن:</div>
 <textarea id=ocrtxt></textarea>
 <div class=row><button onclick="document.getElementById('ocrbox').style.display='none'">بند کریں</button>
 <button id=selocr>سب منتخب</button>
 <button id=transocr>ترجمہ کریں</button></div></div>

<div class=modal id=filebox><div id=fpath>PC فائلیں</div>
 <div id=flist>لوڈ ہو رہا ہے…</div>
 <div class=row><button id=fup>⬆ اوپر</button>
 <button onclick="document.getElementById('filebox').style.display='none'">بند کریں</button></div></div>

<div class=modal id=morebox><div>مزید کام</div>
 <div id=moregrid>
  <div class=row>
   <button data-media=voldown>🔉 آواز کم</button>
   <button data-media=volup>🔊 آواز زیادہ</button>
   <button data-media=mute>🔇 خاموش</button>
  </div>
  <div class=row>
   <button data-media=prev>⏮ پچھلا</button>
   <button data-media=play>⏯ پلے/پاز</button>
   <button data-media=next>⏭ اگلا</button>
  </div>
  <div class=row>
   <button data-power=monitoroff>🖥 مانیٹر بند</button>
   <button data-power=lock>🔒 لاک</button>
   <button data-power=sleep>😴 سلیپ</button>
   <button data-power=restart>🔄 ری اسٹارٹ</button>
   <button data-power=shutdown>⏻ شٹ ڈاؤن</button>
  </div>
  <div class=row><button id=statsbtn>📊 PC کی حالت</button><button id=clipsbtn>📋 کلپ بورڈ تاریخ</button></div>
  <div class=row><button id=searchbtn>🔎 PC میں فائل ڈھونڈیں</button><button id=recbtn>🎥 ریکارڈنگ</button></div>
  <div class=row><button id=micbtn>🎤 مائیک → اسپیکر</button><button id=miccab>🎤 مائیک → مائیک (VB-Cable)</button><button id=tpbtn>🖱 ٹچ پیڈ موڈ</button></div>
  <div class=row><button id=monbtn>🖥 سکرین چنیں</button><button id=appsbtn>📱 ایپ کھولیں</button></div>
  <div class=row><button id=winsbtn>🪟 کھلی ایپس</button><button id=custbtn>⭐ میرے بٹن</button></div>
  <div id=appsrow class=row></div>
  <div class=row style="align-items:center">
   <span style="font-size:14px">🔉</span>
   <input id=volr type=range min=0 max=100 value=50 style="flex:1;min-width:120px">
   <span id=volpct style="font-size:13px;width:34px">—</span>
   <button id=volmute>🔇</button>
  </div>
  <div class=row>
   <button data-dir="Downloads">📥 ڈاؤن لوڈز</button>
   <button data-dir="Desktop">🖥 ڈیسک ٹاپ</button>
   <button data-dir="Documents">📄 ڈاکومنٹس</button>
   <button data-dir="Pictures">🖼 تصاویر</button>
   <button data-dir="">🗂 ہوم</button>
  </div>
  <div style="font-size:13px;opacity:.8">میکرو — ایک کلک پر کئی کام</div>
  <div class=row>
   <button id=macrec>⏺ ریکارڈ شروع</button>
   <button id=macsave>💾 محفوظ کریں</button>
   <button id=macrefresh>🔄</button>
  </div>
  <div id=macrorow class=row></div>
  <div class=row><button onclick="document.getElementById('morebox').style.display='none'">بند کریں</button></div>
 </div>
</div>
<script>
if(document.cookie.indexOf('auth=ok')>-1){
  const lm=document.getElementById('loginmodal'); if(lm) lm.style.display='none';
}
const img=document.getElementById('scr'), hud=document.getElementById('hud'), wrap=document.getElementById('wrap'), statusDot=document.getElementById('status-dot');
let busy=false,last=performance.now(),n=0,bytes=0,offline=false,statsTxt='',retryDelay=1000;
async function loop(){
  if(!busy){busy=true;
    try{const r=await fetch('/frame.jpg?t='+Date.now(),{cache:'no-store'});
      if(!r.ok) throw 0;
      const b=await r.blob();
      if(b.size>500){img.src=URL.createObjectURL(b);n++;bytes+=b.size;}
      offline=false; retryDelay=1000;
      statusDot.style.background='#0f0';
    }catch(e){offline=true; statusDot.style.background='#f00';
      if(retryDelay<10000) retryDelay*=2;
    }
    busy=false;
    setTimeout(loop, offline ? retryDelay : 60);
  } else { setTimeout(loop, 1000); }
  const now=performance.now();
  if(now-last>1000){
    hud.childNodes[1].textContent = offline ? ' ⚠️ کمپیوٹر سے رابطہ نہیں — دوبارہ کوشش…'
      : ' PC Screen  '+n+' fps  '+(bytes/1024).toFixed(0)+' KB/s  ·  '+fgTitle+(statsTxt?'  ·  '+statsTxt:'');
    n=0;bytes=0;last=now;
  }
}
let zoom=1, fgTitle='';
loop();
setInterval(async()=>{try{const j=await (await fetch('/fg')).json();fgTitle=j.title||'';}catch(e){fgTitle='';}},2000);
function inp(x,y,w,h,type){fetch('/input?x='+(x/w).toFixed(4)+'&y='+(y/h).toFixed(4)+'&t='+type);}
const pts=new Map();
let down=false,moved=false,lpTimer=null,lastTap=0,pinchStart=0,pinchZoom=1,touchpad=false,lastP=null;
img.addEventListener('pointerdown',e=>{
  pts.set(e.pointerId,{x:e.clientX,y:e.clientY});
  if(pts.size===2){const a=[...pts.values()];pinchStart=Math.hypot(a[0].x-a[1].x,a[0].y-a[1].y);pinchZoom=zoom;return;}
  const r=img.getBoundingClientRect(), x=e.clientX-r.left, y=e.clientY-r.top;
  down=true;moved=false;lastP={x:e.clientX,y:e.clientY};
  if(!touchpad) inp(x,y,r.width,r.height,'down');
  clearTimeout(lpTimer);
  lpTimer=setTimeout(()=>{if(down&&!moved&&!touchpad){inp(x,y,r.width,r.height,'rdown');inp(x,y,r.width,r.height,'rup');down=false;}},650);
});
img.addEventListener('pointermove',e=>{
  if(!pts.has(e.pointerId)) return;
  pts.set(e.pointerId,{x:e.clientX,y:e.clientY});
  if(pts.size===2){
    const a=[...pts.values()], d=Math.hypot(a[0].x-a[1].x,a[0].y-a[1].y);
    if(pinchStart>20){ zoom=Math.min(4,Math.max(1,pinchZoom*d/pinchStart)); applyZoom(); }
    return;
  }
  if(!down) return;
  moved=true;
  if(touchpad&&lastP){
    const dx=e.clientX-lastP.x, dy=e.clientY-lastP.y;
    lastP={x:e.clientX,y:e.clientY};
    fetch('/track?dx='+dx.toFixed(1)+'&dy='+dy.toFixed(1));
    return;
  }
  const r=img.getBoundingClientRect();
  inp(e.clientX-r.left,e.clientY-r.top,r.width,r.height,'move');
});
img.addEventListener('pointerup',e=>{
  pts.delete(e.pointerId);
  clearTimeout(lpTimer);
  if(!down) return;
  down=false;
  const r=img.getBoundingClientRect();
  if(touchpad){
    if(!moved) inp(e.clientX-r.left,e.clientY-r.top,r.width,r.height,'lclick');
    return;
  }
  inp(e.clientX-r.left,e.clientY-r.top,r.width,r.height,'up');
  const now=Date.now();
  if(!moved && now-lastTap<330){inp(e.clientX-r.left,e.clientY-r.top,r.width,r.height,'dbl');lastTap=0;}
  else if(!moved) lastTap=now;
});
img.addEventListener('pointercancel',e=>{pts.delete(e.pointerId);down=false;});
img.addEventListener('wheel',e=>{e.preventDefault();fetch('/wheel?d='+(e.deltaY>0?-3:3));},{passive:false});
function applyZoom(){ img.style.maxWidth=img.style.maxHeight='none';
  img.style.width=(zoom*100)+'%'; wrap.style.alignItems=zoom>1?'flex-start':'center'; }
document.getElementById('zoom').addEventListener('click',()=>{
  zoom = zoom>=3 ? 1 : (zoom>=2 ? 3 : 2); applyZoom(); hud.textContent='زوم '+zoom+'x';});
const kb=document.getElementById('kb');
kb.addEventListener('input',()=>{const v=kb.value; if(!v) return; kb.value='';fetch('/type?t='+encodeURIComponent(v));});
function key(k){fetch('/key?k='+encodeURIComponent(k));}
document.querySelectorAll('#bar .row button[data-k]').forEach(b=>b.addEventListener('click',()=>key(b.dataset.k)));
document.querySelectorAll('[data-media]').forEach(b=>b.addEventListener('click',()=>{
  fetch('/media?k='+b.dataset.media); hud.textContent='آواز: '+b.textContent;}));
document.querySelectorAll('[data-power]').forEach(b=>b.addEventListener('click',async()=>{
  const t=b.dataset.power, names={lock:'لاک',sleep:'سلیپ',restart:'ری اسٹارٹ',shutdown:'شٹ ڈاؤن',
    monitoroff:'مانیٹر بند',monitoron:'مانیٹر آن'};
  if(t!=='lock'&&t!=='monitoroff'&&!confirm('کمپیوٹر '+names[t]+' کر دیں؟')) return;
  await fetch('/power?t='+t); hud.textContent='حکم بھیجا: '+names[t];}));
function renderExtra(){
  const box=document.getElementById('extra'); box.innerHTML='';
  const list=JSON.parse(localStorage.getItem('keys')||'[]');
  list.forEach((k,i)=>{const b=document.createElement('button'); b.textContent=k;
    b.oncontextmenu=(ev)=>{ev.preventDefault(); if(confirm('حذف: '+k+' ?')){list.splice(i,1);localStorage.setItem('keys',JSON.stringify(list));renderExtra();}};
    b.onclick=()=>key(k); box.appendChild(b);});
}
document.getElementById('addkey').addEventListener('click',()=>{
  const v=prompt('شارٹ کٹ لکھیں، مثلاً: ctrl+shift+t\\n(حذف کے لیے بٹن دیر تک دبائیں)');
  if(!v) return; const list=JSON.parse(localStorage.getItem('keys')||'[]'); list.push(v.trim());
  localStorage.setItem('keys',JSON.stringify(list)); renderExtra();});
renderExtra();
document.getElementById('q').addEventListener('change',e=>fetch('/quality?q='+e.target.value));
document.getElementById('clip').addEventListener('click',async()=>{
  const j=await (await fetch('/clip')).json();
  document.getElementById('cliptxt').value=j.text||'(خالی)';
  document.getElementById('clipbox').style.display='flex';});
document.getElementById('clipsbtn').addEventListener('click',async()=>{
  const j=await (await fetch('/clips')).json();
  const box=document.getElementById('cliph'); box.innerHTML='';
  (j.items||[]).forEach((t,i)=>{
    const b=document.createElement('button');
    b.style.cssText='display:block;width:100%;text-align:right;margin:3px 0;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
    b.textContent=(i+1)+'۔ '+t.slice(0,60);
    b.onclick=async()=>{await fetch('/clippaste?i='+i); hud.textContent='پیسٹ کر دیا';};
    box.appendChild(b);});
  document.getElementById('cliptxt').value=(j.items||[]).join('\n---\n')||'(خالی)';
  document.getElementById('clipbox').style.display='flex';});

/* ---------- open windows ---------- */
async function loadWins(){
  const j=await (await fetch('/wins')).json();
  const box=document.getElementById('winslist'); box.innerHTML='';
  (j.items||[]).forEach(w=>{
    const b=document.createElement('button');
    b.style.cssText='display:block;width:100%;text-align:right;margin:3px 0;font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
    b.textContent=w.t;
    b.onclick=async()=>{await fetch('/win?h='+w.hwnd); hud.textContent='سامنے لایا: '+w.t.slice(0,25);
      document.getElementById('winsbox').style.display='none';};
    box.appendChild(b);});
  if(!(j.items||[]).length) box.textContent='کوئی کھلی ونڈو نہیں';
}
document.getElementById('winsbtn').addEventListener('click',()=>{
  document.getElementById('winsbox').style.display='flex'; loadWins();});
document.getElementById('winsrefresh').addEventListener('click',loadWins);

/* ---------- custom buttons ---------- */
let custs=JSON.parse(localStorage.getItem('custs')||'[]');
function runCust(c){
  if(c.a.startsWith('app:')) return fetch('/launch?n='+encodeURIComponent(c.a.slice(4)));
  if(c.a.startsWith('url:')) return fetch('/openurl?u='+encodeURIComponent(c.a.slice(4)));
  if(c.a.startsWith('key:')) return fetch('/key?k='+encodeURIComponent(c.a.slice(4)));
  return Promise.resolve();
}
function renderCust(){
  const g=document.getElementById('custgrid'); g.innerHTML='';
  custs.forEach((c,i)=>{
    const b=document.createElement('button'); b.textContent=c.n;
    b.onclick=()=>{runCust(c); hud.textContent='چلایا: '+c.n;};
    b.oncontextmenu=(e)=>{e.preventDefault();
      if(confirm('حذف کریں: '+c.n+' ?')){custs.splice(i,1);
        localStorage.setItem('custs',JSON.stringify(custs)); renderCust();}};
    g.appendChild(b);});
  if(!custs.length){const s2=document.createElement('span'); s2.style.opacity='.6';
    s2.textContent='ابھی کوئی بٹن نہیں — «+ نیا بٹن» دبائیں'; g.appendChild(s2);}
}
document.getElementById('custbtn').addEventListener('click',()=>{
  document.getElementById('custbox').style.display='flex'; renderCust();});
document.getElementById('custadd').addEventListener('click',()=>{
  const n=prompt('بٹن کا نام (مثلاً یوٹیوب):'); if(!n) return;
  const a=prompt('کام لکھیں:\napp:Chrome  → ایپ کھولنا\nurl:https://youtube.com → ویب سائٹ\nkey:ctrl+l → شارٹ کٹ');
  if(!a) return;
  custs.push({n:n,a:a}); localStorage.setItem('custs',JSON.stringify(custs)); renderCust();});
document.getElementById('pushclip').addEventListener('click',async()=>{
  const txt=document.getElementById('cliptxt').value;
  await fetch('/clipboard',{method:'POST',body:txt});
  hud.textContent='کلپ بورڈ PC پر بھیج دیا';});
document.getElementById('selclip').addEventListener('click',()=>{const t=document.getElementById('cliptxt');t.focus();t.select();});
document.getElementById('selocr').addEventListener('click',()=>{const t=document.getElementById('ocrtxt');t.focus();t.select();});
document.getElementById('up').addEventListener('change',async e=>{
  const f=e.target.files[0]; if(!f) return; hud.textContent='بھیجا جا رہا ہے: '+f.name;
  try{const r=await fetch('/upload?name='+encodeURIComponent(f.name),{method:'POST',body:f});
    hud.textContent = r.ok ? 'فائل محفوظ: '+f.name : 'فائل نہ بھیجی جا سکی';
  }catch(err){hud.textContent='فائل نہ بھیجی جا سکی';}});
document.getElementById('shot').addEventListener('click',()=>{
  const a=document.createElement('a'); a.href='/shot.png?t='+Date.now();
  a.download='pc-'+Date.now()+'.jpg'; document.body.appendChild(a); a.click(); a.remove();
  hud.textContent='سکرین شاٹ ڈاؤن لوڈ ہو رہا ہے…';});
document.getElementById('ocr').addEventListener('click',async()=>{
  hud.textContent='متن پڑھا جا رہا ہے…';
  try{const j=await (await fetch('/ocr',{method:'POST'})).json();
    document.getElementById('ocrtxt').value=j.text||('نہیں پڑھ سکا: '+(j.error||''));
    document.getElementById('ocrbox').style.display='flex'; hud.textContent='PC Screen';
  }catch(e){hud.textContent='OCR ناکام';}});
let aud=null;
document.getElementById('audio').addEventListener('click',()=>{
  const b=document.getElementById('audio');
  if(aud){aud.pause();aud.src='';aud=null;b.textContent='🔊 آواز';hud.textContent='آواز بند';return;}
  aud=new Audio('/audio.mp3?t='+Date.now()); aud.play().catch(()=>{});
  b.textContent='🔇 بند کریں'; hud.textContent='آواز چل رہی ہے…';});
document.getElementById('more').addEventListener('click',()=>{
  document.getElementById('morebox').style.display='flex'; loadApps();});
document.getElementById('statsbtn').addEventListener('click',async()=>{
  const j=await (await fetch('/stats')).json();
  statsTxt='CPU '+j.cpu+'%  RAM '+j.ram+'%';
  hud.textContent='CPU '+j.cpu+'%  RAM '+j.ram+'% ('+j.ram_free_gb+'GB آزاد)  C: '+j.disk+'  اپ ٹائم '+j.uptime_h+' گھنٹے';
  setTimeout(()=>{statsTxt='';},12000);});
document.getElementById('searchbtn').addEventListener('click',async()=>{
  const q=prompt('فائل کا نام لکھیں:'); if(!q) return;
  hud.textContent='ڈھونڈ رہا ہے…';
  const j=await (await fetch('/search?q='+encodeURIComponent(q))).json();
  const box=document.getElementById('flist'); box.innerHTML='';
  (j.items||[]).forEach(it=>{const a=document.createElement('a');
    a.textContent='📄 '+it.n+'  ('+Math.round((it.s||0)/1024)+' KB)';
    a.href='/file?p='+encodeURIComponent(it.p); a.download=it.n; box.appendChild(a);});
  if(!(j.items||[]).length) box.textContent='کچھ نہیں ملا';
  document.getElementById('fpath').textContent='🔎 '+q;
  document.getElementById('filebox').style.display='flex'; hud.textContent='PC Screen';});
let fpath='';
async function loadDir(p){
  const j=await (await fetch('/files?p='+encodeURIComponent(p))).json();
  if(!j.items){document.getElementById('flist').textContent='نہیں کھل سکا';return;}
  fpath=j.path; document.getElementById('fpath').textContent='📁 '+(fpath||'Home');
  const box=document.getElementById('flist'); box.innerHTML='';
  j.items.forEach(it=>{
    if(it.d){const d=document.createElement('div'); d.textContent='📁 '+it.n;
      d.onclick=()=>loadDir((fpath?fpath+'/':'')+it.n); box.appendChild(d);}
    else{const a=document.createElement('a'); a.textContent='📄 '+it.n+'  ('+Math.round((it.s||0)/1024)+' KB)';
      a.href='/file?p='+encodeURIComponent((fpath?fpath+'/':'')+it.n); a.download=it.n; box.appendChild(a);}});
}
document.getElementById('files').addEventListener('click',()=>{
  document.getElementById('filebox').style.display='flex'; loadDir(fpath||'');});
document.getElementById('fup').addEventListener('click',()=>{
  const parts=fpath.split('/').filter(Boolean); parts.pop(); loadDir(parts.join('/'));});
document.getElementById('recbtn').addEventListener('click',async()=>{
  const b=document.getElementById('recbtn');
  if(b.dataset.on==='1'){
    const j=await (await fetch('/rec?t=stop')).json();
    b.dataset.on='0'; b.textContent='🎥 ریکارڈنگ';
    if(j.file){const a=document.createElement('a'); a.href='/recfile?n='+encodeURIComponent(j.file);
      a.download=j.file; document.body.appendChild(a); a.click(); a.remove(); hud.textContent='ریکارڈنگ محفوظ: '+j.file;}
    else hud.textContent='ریکارڈنگ نہ بن سکی';
  } else {await fetch('/rec?t=start'); b.dataset.on='1'; b.textContent='⏹ ریکارڈنگ بند کریں'; hud.textContent='ریکارڈنگ چل رہی ہے…';}});
let micOn=false,micCtx=null,micStream=null,micProc=null,micMode='';
const micLabels={speakers:'🎤 مائیک → اسپیکر',cable:'🎤 مائیک → مائیک (VB-Cable)'};
async function micOff(){
  micOn=false; try{micStream.getTracks().forEach(t=>t.stop());}catch(e){}
  try{micCtx.close();}catch(e){}
  try{micProc.disconnect();}catch(e){}
  await fetch('/mic?t=stop').catch(()=>{});
  Object.keys(micLabels).forEach(k=>document.getElementById(k==='cable'?'miccab':'micbtn').textContent=micLabels[k]);
  micMode=''; hud.textContent='مائیک بند';
}
async function micOn_go(mode){
  try{
    if(!(window.isSecureContext||location.hostname==='localhost')){
      hud.textContent='مائیک کے لیے https لنک کھولیں: https://'+location.hostname+':8443/';
      return;
    }
    micStream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    micCtx=new (window.AudioContext||window.webkitAudioContext)();
    const src=micCtx.createMediaStreamSource(micStream);
    const proc=micCtx.createScriptProcessor(4096,1,1);
    await fetch('/mic?t=start&rate='+micCtx.sampleRate+'&out='+mode);
    proc.onaudioprocess=ev=>{
      if(!micOn) return;
      const f=ev.inputBuffer.getChannelData(0); const s=new Int16Array(f.length);
      for(let i=0;i<f.length;i++){let v=Math.max(-1,Math.min(1,f[i]));s[i]=v<0?v*0x8000:v*0x7fff;}
      fetch('/micpush',{method:'POST',body:s.buffer}).catch(()=>{});
    };
    src.connect(proc); proc.connect(micCtx.destination); micProc=proc; micOn=true; micMode=mode;
    const b=document.getElementById(mode==='cable'?'miccab':'micbtn');
    b.textContent='⏹ مائیک بند کریں';
    hud.textContent = mode==='cable' ? 'فون کا مائیک اب PC کا مائیک (CABLE Output) ہے' : 'فون کا مائیک PC کے اسپیکر پر چل رہا ہے';
  }catch(e){hud.textContent='مائیک نہیں کھل سکا: '+(e&&e.name?e.name:e);}
}
function micToggle(mode){
  if(micOn){ const again = (micMode===mode); micOff().then(()=>{ if(!again) micOn_go(mode); }); }
  else micOn_go(mode);
}
document.getElementById('micbtn').addEventListener('click',()=>micToggle('speakers'));
document.getElementById('miccab').addEventListener('click',()=>micToggle('cable'));
document.getElementById('tpbtn').addEventListener('click',()=>{
  touchpad=!touchpad; document.getElementById('tpbtn').textContent = touchpad?'🖱 ٹچ پیڈ: چالو':'🖱 ٹچ پیڈ موڈ';
  hud.textContent = touchpad?'ٹچ پیڈ موڈ: انگلی سے ماؤس چلائیں، ٹیپ = کلک':'ٹچ پیڈ بند';});
document.getElementById('monbtn').addEventListener('click',async()=>{
  const j=await (await fetch('/monitors')).json();
  const m=j.items||[];
  const msg=m.map(x=>(x.i+1)+') '+x.w+'x'+x.h+(x.primary?' (مرکزی)':'')).join('\\n');
  const pick=prompt('کون سی سکرین؟ نمبر لکھیں:\\n'+msg, '1');
  if(!pick) return;
  await fetch('/monitor?i='+(parseInt(pick)-1)); hud.textContent='سکرین '+pick+' منتخب';});
async function loadApps(){
  const j=await (await fetch('/apps')).json(); const row=document.getElementById('appsrow'); row.innerHTML='';
  Object.keys(j.items||{}).forEach(name=>{const b=document.createElement('button'); b.textContent='▶ '+name;
    b.onclick=async()=>{await fetch('/launch?n='+encodeURIComponent(name)); hud.textContent=name+' کھولا جا رہا ہے';};
    const f=document.createElement('button'); f.textContent=favs.includes(name)?'★':'☆';
    f.style.padding='7px 5px'; f.onclick=()=>{
      if(favs.includes(name)) favs=favs.filter(x=>x!==name);
      else favs.push(name);
      localStorage.setItem('favs',JSON.stringify(favs)); loadApps(); renderFavs();
    };
    const box=document.createElement('div'); box.style.display='flex'; box.append(f,b); row.appendChild(box);});
  const add=document.createElement('button'); add.textContent='+ ایپ';
  add.onclick=async()=>{const n=prompt('نام:'); if(!n) return;
    const c=prompt('پروگرام، مثلاً notepad.exe یا C:\\\\path\\\\app.exe'); if(!c) return;
    await fetch('/appsadd?n='+encodeURIComponent(n)+'&c='+encodeURIComponent(c)); loadApps();};
  row.appendChild(add);
}
document.getElementById('transocr').addEventListener('click', async()=>{
    const t=document.getElementById('ocrtxt'); hud.textContent='ترجمہ ہو رہا ہے…';
    const res=await (await fetch('/translate?t='+encodeURIComponent(t.value))).json();
    t.value=res.text; hud.textContent='PC Screen';
});

/* ---------- favs ---------- */
let favs=JSON.parse(localStorage.getItem('favs')||'[]');
function renderFavs(){
  const row=document.getElementById('favs'); row.innerHTML='';
  favs.forEach(n=>{const b=document.createElement('button'); b.textContent='⭐ '+n;
    b.onclick=async()=>{await fetch('/launch?n='+encodeURIComponent(n)); hud.textContent=n+' کھولا جا رہا ہے';};
    row.appendChild(b);});
}
renderFavs();

/* ---------- theme ---------- */
const themeBtn=document.getElementById('themebtn');
function applyTheme(light){document.body.classList.toggle('light',light);
  localStorage.setItem('light',light?'1':'0');
  themeBtn.textContent=light?'🌙 رات':'🌗 دن';}
applyTheme(localStorage.getItem('light')==='1');
themeBtn.addEventListener('click',()=>applyTheme(!document.body.classList.contains('light')));

/* ---------- floating keyboard ---------- */
const fkb=document.getElementById('fkb'), fkbta=document.getElementById('fkbta'), fkbdrag=document.getElementById('fkbdrag');
let fkbPos=JSON.parse(localStorage.getItem('fkbpos')||'null');
function placeFkb(){
  if(!fkbPos){fkb.style.left='6px';fkb.style.right='6px';fkb.style.bottom='210px';fkb.style.top='auto';return;}
  fkb.style.left=fkbPos.x+'px'; fkb.style.top=fkbPos.y+'px';
  fkb.style.right='auto'; fkb.style.bottom='auto';
}
document.getElementById('fkbbtn').addEventListener('click',()=>{
  const on=fkb.style.display!=='flex'; fkb.style.display=on?'flex':'none';
  if(on){placeFkb(); fkbta.focus();}
});
document.getElementById('fkbclose').addEventListener('click',()=>{fkb.style.display='none';});
document.getElementById('fkbsend').addEventListener('click',()=>{
  const v=fkbta.value; if(!v) return; fkbta.value='';
  fetch('/type?t='+encodeURIComponent(v)); hud.textContent='بھیجا: '+v.slice(0,20);
});
fkbta.addEventListener('input',()=>{const v=fkbta.value; if(!v) return; fkbta.value=''; fetch('/type?t='+encodeURIComponent(v));});
document.querySelectorAll('#fkb [data-k]').forEach(b=>b.addEventListener('click',()=>key(b.dataset.k)));
let dragging=null;
fkbdrag.addEventListener('pointerdown',e=>{
  const r=fkb.getBoundingClientRect();
  dragging={dx:e.clientX-r.left,dy:e.clientY-r.top};
  fkb.setPointerCapture(e.pointerId);
});
fkbdrag.addEventListener('pointermove',e=>{
  if(!dragging) return;
  let x=Math.max(0,Math.min(innerWidth-80,e.clientX-dragging.dx));
  let y=Math.max(0,Math.min(innerHeight-60,e.clientY-dragging.dy));
  fkb.style.left=x+'px'; fkb.style.top=y+'px'; fkb.style.right='auto'; fkb.style.bottom='auto';
  fkbPos={x:x,y:y};
});
fkbdrag.addEventListener('pointerup',()=>{if(dragging){localStorage.setItem('fkbpos',JSON.stringify(fkbPos));dragging=null;}});

/* ---------- macros ---------- */
let macRecOn=false;
async function loadMacros(){
  const j=await (await fetch('/macro?t=list')).json();
  const row=document.getElementById('macrorow'); row.innerHTML='';
  (j.items||[]).forEach(m=>{
    const b=document.createElement('button'); b.textContent='▶ '+m.n+' ('+m.c+')';
    b.onclick=async()=>{hud.textContent='میکرو چل رہا ہے: '+m.n;
      await fetch('/macro?t=run&n='+encodeURIComponent(m.n)); hud.textContent='میکرو مکمل: '+m.n;};
    b.oncontextmenu=(ev)=>{ev.preventDefault();
      if(confirm('میکرو حذف کریں: '+m.n+' ?')){fetch('/macro?t=del&n='+encodeURIComponent(m.n)).then(loadMacros);}};
    row.appendChild(b);
  });
  if(!(j.items||[]).length){const s=document.createElement('span'); s.style.opacity='.6'; s.textContent='ابھی کوئی میکرو نہیں'; row.appendChild(s);}
}
document.getElementById('macrec').addEventListener('click',async e=>{
  macRecOn=!macRecOn;
  await fetch('/macro?t=rec&on='+(macRecOn?'1':'0'));
  e.target.textContent = macRecOn?'⏹ ریکارڈنگ بند کریں':'⏺ ریکارڈ شروع';
  hud.textContent = macRecOn?'میکرو ریکارڈ ہو رہا ہے — اب جو کام کریں گے وہ محفوظ ہوں گے':'ریکارڈنگ بند';
});
document.getElementById('macsave').addEventListener('click',async()=>{
  const n=prompt('میکرو کا نام:'); if(!n) return;
  const j=await (await fetch('/macro?t=save&n='+encodeURIComponent(n))).json();
  hud.textContent = j.saved ? 'میکرو محفوظ: '+n+' ('+j.saved+' کام)' : 'کوئی کام ریکارڈ نہیں ہوا';
  loadMacros();
});
document.getElementById('macrefresh').addEventListener('click',loadMacros);

/* ---------- volume ---------- */
const volr=document.getElementById('volr'), volpct=document.getElementById('volpct');
async function volSync(){
  try{const j=await (await fetch('/volstate')).json();
    if(j.ok){volr.value=j.v; volpct.textContent=j.v+'%'; volpct.style.opacity=j.mute?'0.4':'1';}
  }catch(e){}
}
let volT=null;
volr.addEventListener('input',()=>{volpct.textContent=volr.value+'%';
  clearTimeout(volT);
  volT=setTimeout(()=>{fetch('/vol?v='+volr.value);},180);});
volr.addEventListener('change',()=>{fetch('/vol?v='+volr.value).then(volSync);});
document.getElementById('volmute').addEventListener('click',async()=>{
  await fetch('/volmute'); volSync();});
volSync(); setInterval(volSync,15000);

/* ---------- quick folders ---------- */
document.querySelectorAll('button[data-dir]').forEach(b=>b.addEventListener('click',()=>{
  document.getElementById('morebox').style.display='none';
  loadDir(b.dataset.dir);
  document.getElementById('filebox').style.display='flex';}));

/* ---------- health ---------- */
async function healthSync(){
  try{
    const j=await (await fetch('/stats')).json();
    const h=document.getElementById('health');
    let t='CPU '+j.cpu+'% · RAM '+j.ram+'%';
    if(j.batt && j.batt>0) t+=' · 🔋 '+j.batt+'%';
    h.textContent=t;
  }catch(e){}
}
healthSync(); setInterval(healthSync,12000);
</script></body></html>"""


def do_input(q):
    try:
        x = float(q["x"][0]); y = float(q["y"][0]); t = q["t"][0]
        if t in ("down", "dbl", "lclick"):
            mac_log({"t": "click", "x": round(x, 4), "y": round(y, 4)})
        sw = user32.GetSystemMetrics(0); sh = user32.GetSystemMetrics(1)
        user32.SetCursorPos(int(x * sw), int(y * sh))
        if t == "down":
            user32.mouse_event(0x0002, 0, 0, 0, 0)
        elif t == "up":
            user32.mouse_event(0x0004, 0, 0, 0, 0)
        elif t == "lclick":
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
        elif t == "rdown":
            user32.mouse_event(0x0008, 0, 0, 0, 0)
        elif t == "rup":
            user32.mouse_event(0x0010, 0, 0, 0, 0)
        elif t == "dbl":
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
            time.sleep(0.05)
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
    except Exception:
        pass


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _send(self, body, ctype="text/plain; charset=utf-8", code=200, extra=None):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj):
        self._send(json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        if self.path.startswith('/login'):
            handle_login(self); return
        if not check_auth(self) and self.path.split('?')[0] not in ('/', '/index.html'):
            self.send_response(401); self.send_header('Content-Length', '0'); self.end_headers(); return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        if p in ("/", "/index.html"):
            self._send(PAGE, "text/html; charset=utf-8")
        elif p == "/frame.jpg":
            jpg = state["jpg"]
            if not jpg:
                self._send("no frame", code=503)
            else:
                self._send(jpg, "image/jpeg")
        elif p == "/shot.png":
            self._send(grab_jpeg(0, 2), "image/jpeg",
                       extra={"Content-Disposition": 'attachment; filename="pc-screen.jpg"'})
        elif p == "/input":
            do_input(q); self._send("", code=204)
        elif p == "/track":
            try:
                dx = float(q.get("dx", ["0"])[0]); dy = float(q.get("dy", ["0"])[0])
                user32.mouse_event(0x0001, int(dx * 1.8), int(dy * 1.8), 0, 0)
            except Exception:
                pass
            self._send("", code=204)
        elif p == "/wheel":
            try:
                d = int(q.get("d", ["0"])[0])
                user32.mouse_event(0x0800, 0, 0, d * 120, 0)
            except Exception:
                pass
            self._send("", code=204)
        elif p == "/type":
            try:
                txt = unquote(q.get("t", [""])[0])
                mac_log({"t": "type", "v": txt})
                paste_text(txt)
            except Exception as e:
                print("type err", e)
            self._send("", code=204)
        elif p == "/key":
            try:
                k = unquote(q.get("k", [""])[0])
                mac_log({"t": "key", "v": k})
                press_key(k)
            except Exception as e:
                print("key err", e)
            self._send("", code=204)
        elif p == "/media":
            k = q.get("k", [""])[0]
            if k in MEDIA:
                mac_log({"t": "media", "v": k})
                tap_vk(MEDIA[k])
            self._send("", code=204)
        elif p == "/macro":
            t = q.get("t", ["list"])[0]
            name = unquote(q.get("n", [""])[0]).strip()
            if t == "rec":
                state["mac_rec"] = q.get("on", ["0"])[0] == "1"
                if state["mac_rec"]:
                    state["mac_buf"] = []
                self._json({"ok": True, "rec": state["mac_rec"], "count": len(state["mac_buf"])})
            elif t == "save":
                buf = list(state["mac_buf"])
                if name and buf:
                    d = load_macros()
                    d[name] = buf
                    save_macros(d)
                self._json({"saved": len(buf) if name else 0})
            elif t == "run":
                self._json({"steps": mac_run(name)})
            elif t == "del":
                d = load_macros()
                d.pop(name, None)
                save_macros(d)
                self._json({"ok": True})
            else:
                self._json({"items": [{"n": k, "c": len(v)} for k, v in load_macros().items()]})
        elif p == "/quality":
            v = q.get("q", ["mid"])[0]
            if v in QUALITY:
                state["quality"] = v
                state["restart"] = True
            self._json({"q": state["quality"]})
        elif p == "/clip":
            self._json({"text": get_clipboard()})
        elif p == "/clips":
            self._json({"items": clip_hist[:10]})
        elif p == "/clippaste":
            try:
                i = int(q.get("i", ["0"])[0])
                txt = clip_hist[i] if 0 <= i < len(clip_hist) else ""
                if txt:
                    paste_text(txt)
                self._json({"ok": bool(txt)})
            except Exception:
                self._json({"ok": False})
        elif p == "/volstate":
            self._json(vol_state())
        elif p == "/vol":
            self._json({"ok": vol_set(q.get("v", ["0"])[0]), **vol_state()})
        elif p == "/volmute":
            self._json({"ok": vol_mute_toggle(), **vol_state()})
        elif p == "/wins":
            self._json({"items": get_windows()})
        elif p == "/win":
            self._json({"ok": switch_to_window(q.get("h", ["0"])[0])})
        elif p == "/openurl":
            u = unquote(q.get("u", [""])[0])
            if u.startswith(("http://", "https://")):
                try:
                    os.startfile(u)
                except Exception:
                    pass
            self._json({"ok": bool(u)})
        elif p == "/fg":
            self._json({"title": fg_title()})
        elif p == "/stats":
            self._json(stats())
        elif p == "/info":
            self._json({"port": PORT, "fg": fg_title(), **addresses()})
        elif p == "/power":
            self._json({"ok": power(q.get("t", [""])[0])})
        elif p == "/monitors":
            self._json({"items": monitors()})
        elif p == "/monitor":
            try:
                i = int(q.get("i", ["0"])[0])
            except Exception:
                i = 0
            state["monitor"] = i if 0 <= i < len(monitors()) else 0
            state["restart"] = True
            self._json({"i": state["monitor"]})
        elif p == "/files":
            d = list_dir(q.get("p", [""])[0])
            self._json(d if d else {"items": None})
        elif p == "/search":
            self._json({"items": search_files(q.get("q", [""])[0])})
        elif p == "/file":
            target = safe_path(unquote(q.get("p", [""])[0]))
            if not target or not os.path.isfile(target):
                self._send("not found", code=404)
                return
            try:
                st = os.path.getsize(target)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(st))
                self.send_header("Content-Disposition",
                                 'attachment; filename="%s"' % os.path.basename(target).replace('"', ""))
                self.end_headers()
                with open(target, "rb") as f:
                    while True:
                        c = f.read(65536)
                        if not c:
                            break
                        self.wfile.write(c)
            except Exception as e:
                print("file send err", e)
        elif p == "/recfile":
            name = os.path.basename(unquote(q.get("n", [""])[0]))
            target = os.path.join(REC_DIR, name)
            if not name or not os.path.isfile(target):
                self._send("not found", code=404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(os.path.getsize(target)))
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
            self.end_headers()
            with open(target, "rb") as f:
                while True:
                    c = f.read(65536)
                    if not c:
                        break
                    self.wfile.write(c)
        elif p == "/rec":
            if q.get("t", ["start"])[0] == "start":
                self._json({"ok": rec_start()})
            else:
                self._json({"file": rec_stop()})
        elif p == "/mic":
            if q.get("t", ["start"])[0] == "start":
                try:
                    rate = int(q.get("rate", ["48000"])[0])
                except Exception:
                    rate = 48000
                self._json({"ok": mic_start(rate, q.get("out", ["speakers"])[0])})
            else:
                mic_stop()
                self._json({"ok": True})
        elif p == "/apps":
            self._json({"items": load_apps()})
        elif p == "/appsadd":
            apps = load_apps()
            n = unquote(q.get("n", [""])[0]).strip()
            c = unquote(q.get("c", [""])[0]).strip()
            if n and c:
                apps[n] = c
                save_apps(apps)
            self._json({"items": apps})
        elif p == "/launch":
            self._json({"ok": launch(unquote(q.get("n", [""])[0]))})
        elif p == "/translate":
            text = unquote(q.get("t", [""])[0])
            if text:
                key = google_key()
                if key:
                    import base64
                    prompt = f"Translate the following text to Urdu if it's in English, or to English if it's in Urdu. Output ONLY the translation. Text: {text}"
                    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
                    req = urllib.request.Request(
                        f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent?key={key}",
                        data=body, headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=30) as r:
                        d = json.load(r)
                    text = d["candidates"][0]["content"]["parts"][0].get("text", "")
            self._json({"text": text})
        else:
            self._send("not found", code=404)

    def stream_audio(self):
        if not (os.path.isfile(AUDIO_PY) and os.path.isfile(AUDIO_SRC)):
            self._send("audio not available", code=503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        proc = subprocess.Popen([AUDIO_PY, AUDIO_SRC], stdout=subprocess.PIPE, bufsize=0, creationflags=NOWIN)
        try:
            while True:
                chunk = proc.stdout.read(2048)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except Exception:
            pass
        finally:
            try:
                proc.kill()
            except Exception:
                pass

    def do_POST(self):
        if not check_auth(self):
            self.send_response(401); self.end_headers(); return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/upload":
            name = os.path.basename(unquote(q.get("name", ["upload.bin"])[0])) or "upload.bin"
            length = int(self.headers.get("Content-Length") or 0)
            dest = os.path.join(UPLOAD_DIR, f"{time.strftime('%Y%m%d-%H%M%S')}-{name}")
            got = 0
            with open(dest, "wb") as f:
                while got < length:
                    chunk = self.rfile.read(min(65536, length - got))
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
            self._json({"ok": True, "path": dest})
        elif u.path == "/ocr":
            jpg = grab_jpeg(1920, 4)
            if not jpg:
                self._json({"text": "", "error": "سکرین نہ مل سکی"})
                return
            text, err = ocr_text(jpg)
            self._json({"text": text, "error": err})
        elif u.path == "/micpush":
            length = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(length) if length else b""
            ok = mic_push(data) if data else False
            if ok:
                state["mic_bytes"] += len(data)
            self.send_response(204 if ok else 503)
            self.end_headers()
        elif u.path == "/micstate":
            p = state.get("mic")
            self._json({"running": bool(p and p.poll() is None),
                        "mode": state.get("mic_mode", ""),
                        "bytes": state.get("mic_bytes", 0),
                        "audio_prev": state.get("audio_prev")})
        elif u.path == "/clipboard":
            length = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(length).decode('utf-8', errors='ignore') if length else ""
            set_clipboard(data)
            self._json({"ok": True})
        else:
            self._send("not found", code=404)


if __name__ == "__main__":
    threading.Thread(target=capture_loop, daemon=True).start()
    threading.Thread(target=clip_watch, daemon=True).start()
    time.sleep(2)
    a = addresses()
    print("PC screen ready on port", PORT)
    if a.get("tailscale"):
        print("  Tailscale:", f"http://{a['tailscale']}:{PORT}/")
    if a.get("lan"):
        print("  Wi-Fi:", f"http://{a['lan']}:{PORT}/")
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    # Second listener with TLS: phone browsers only allow the microphone on a
    # secure (https) page, so the mic buttons need this one.
    try:
        import ssl, threading
        cert, key = os.path.join(BASE, "cert.pem"), os.path.join(BASE, "key.pem")
        if os.path.isfile(cert) and os.path.isfile(key):
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
            tls = ThreadingHTTPServer(("0.0.0.0", TLSPORT), H)
            tls.socket = ctx.wrap_socket(tls.socket, server_side=True)
            threading.Thread(target=tls.serve_forever, daemon=True).start()
            print("  https:", f"https://{a.get('tailscale') or a.get('lan')}:{TLSPORT}/")
    except Exception as e:
        print("  https off:", e)
    srv.serve_forever()
