"""Get or set the Windows default playback device.
Usage: venv-audio\\Scripts\\python.exe audio_default.py get
       venv-audio\\Scripts\\python.exe audio_default.py set "CABLE Input"
"""
import sys

from pycaw.utils import AudioUtilities  # import first: sets COM apartment
import soundcard as sc

mode = sys.argv[1] if len(sys.argv) > 1 else "get"

if mode == "get":
    print(sc.default_speaker().name)
elif mode == "set":
    sub = sys.argv[2] if len(sys.argv) > 2 else ""
    devs = {d.FriendlyName: d for d in AudioUtilities.GetAllDevices()}
    hit = [d for n, d in devs.items() if sub.lower() in n.lower()]
    if not hit:
        print("notfound", file=sys.stderr)
        sys.exit(2)
    AudioUtilities.SetDefaultDevice(hit[0].id)
    print(hit[0].FriendlyName)
