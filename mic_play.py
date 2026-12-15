"""Play raw s16le mono PCM from stdin to a chosen output device.
Usage: venv-audio\\Scripts\\python.exe mic_play.py <sample_rate> [device_substring]
  device_substring: "CABLE Input" -> VB-Cable (PC apps see it as a microphone), empty -> default speaker
"""
import sys
import numpy as np
import soundcard as sc


def pick(want):
    if want:
        for s in sc.all_speakers():
            if want.lower() in s.name.lower():
                return s
    return sc.default_speaker()


def main():
    rate = int(sys.argv[1]) if len(sys.argv) > 1 else 48000
    dev = pick(sys.argv[2] if len(sys.argv) > 2 else "")
    print("playing to:", dev.name, file=sys.stderr)
    try:
        with dev.player(samplerate=rate, channels=1) as p:
            stdin = sys.stdin.buffer
            rest = b""
            while True:
                chunk = stdin.read(16384)
                if not chunk:
                    break
                data = rest + chunk
                if len(data) % 2:
                    data, rest = data[:-1], data[-1:]
                else:
                    rest = b""
                if data:
                    p.play(np.frombuffer(data, dtype=np.int16))
    except Exception as e:
        print("mic_play err:", e, file=sys.stderr)


main()
