"""Capture PC speaker audio (WASAPI loopback) -> mp3 on stdout.
Usage: venv-audio\\Scripts\\python.exe audio_src.py > audio.mp3
"""
import subprocess, sys
import soundcard as sc

FF = ["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", "44100", "-ac", "2",
      "-i", "pipe:0", "-f", "mp3", "-b:a", "96k", "pipe:1"]

def main():
    spk = sc.default_speaker()
    mic = sc.get_microphone(spk.name, include_loopback=True)
    p = subprocess.Popen(FF, stdin=subprocess.PIPE, stdout=sys.stdout.buffer, bufsize=0)
    try:
        with mic.recorder(samplerate=44100, channels=2) as rec:
            while True:
                data = rec.record(numframes=4096)
                p.stdin.write(data.tobytes())
                p.stdin.flush()
    except BrokenPipeError:
        pass
    except Exception as e:
        print("audio err:", e, file=sys.stderr)
    finally:
        try:
            p.kill()
        except Exception:
            pass

main()
