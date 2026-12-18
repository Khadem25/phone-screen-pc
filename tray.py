"""System-tray launcher for pc_screen.py.

Starts the phone screen-sharing server in the background with NO taskbar
window, and puts a small blue monitor icon in the Windows notification area
(the tray).  Click / double-click the icon to open the control page on this
PC; right-click for the menu (open page, copy phone link, show links, quit).

Run with the console-less interpreter:
    venv-audio\\Scripts\\pythonw.exe tray.py
"""
import ctypes
import os
import runpy
import subprocess
import sys
import threading
import webbrowser

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)

# pythonw has no console: send anything the server prints to tray.log
LOG = os.path.join(BASE, "tray.log")
_log = open(LOG, "a", encoding="utf-8", errors="replace", buffering=1)
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = _log

PORT = int(os.environ.get("PCSCREEN_PORT", "8089"))
TLSPORT = int(os.environ.get("PCSCREEN_TLSPORT", "8443"))


def _server():
    try:
        runpy.run_path(os.path.join(BASE, "pc_screen.py"), run_name="__main__")
    except SystemExit:
        pass
    except Exception:
        import traceback
        traceback.print_exc()
    print("pc_screen server thread stopped", flush=True)


threading.Thread(target=_server, name="pc-screen-server", daemon=True).start()
# give the server a moment so the first click on the link works
threading.Event().wait(1.5)


def _tailscale_ip():
    try:
        out = subprocess.run(["ipconfig"], capture_output=True, text=True, timeout=10).stdout
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("IPv4"):
                ip = s.split(":")[-1].strip()
                if ip.startswith("100."):
                    return ip
    except Exception:
        pass
    return ""


def _links():
    ts = _tailscale_ip()
    lines = ["This PC:  http://127.0.0.1:%d/" % PORT]
    if ts:
        lines.append("Phone:    http://%s:%d/" % (ts, PORT))
        lines.append("Phone mic (https): https://%s:%d/" % (ts, TLSPORT))
    return lines


def _msgbox(title, text):
    try:
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
    except Exception:
        pass


def _open_pc(icon=None, item=None):
    webbrowser.open("http://127.0.0.1:%d/" % PORT)


def _copy_link(icon=None, item=None):
    ts = _tailscale_ip()
    link = ("http://%s:%d/" % (ts, PORT)) if ts else ("http://127.0.0.1:%d/" % PORT)
    try:
        import pc_screen
        pc_screen.set_clipboard(link)
    except Exception:
        pass
    _msgbox("PC Screen on Phone", "Phone link copied:\n" + link)


def _show_links(icon=None, item=None):
    _msgbox("PC Screen on Phone", "\n".join(_links()))


def _quit(icon=None, item=None):
    try:
        icon.stop()
    finally:
        os._exit(0)


def _icon_image():
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, 62, 62), radius=14, fill=(37, 99, 235, 255))
    d.rounded_rectangle((12, 15, 52, 39), radius=3, outline="white", width=4)
    d.rectangle((27, 43, 37, 48), fill="white")
    d.rectangle((20, 49, 44, 53), fill="white")
    return img


def main():
    import pystray
    from pystray import Menu, MenuItem
    menu = Menu(
        MenuItem("Open control page (this PC)", _open_pc, default=True),
        MenuItem("Copy phone link", _copy_link),
        MenuItem("Show links", _show_links),
        Menu.SEPARATOR,
        MenuItem("Quit PC Screen", _quit),
    )
    icon = pystray.Icon("pc_screen", _icon_image(), "PC Screen on Phone", menu)
    icon.run()


if __name__ == "__main__":
    main()
