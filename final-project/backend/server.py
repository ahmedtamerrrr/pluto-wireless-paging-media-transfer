import argparse
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pathlib import Path
import json, base64, io, math, wave
import numpy as np
import functions.media.media as team1
import functions.analysis.metrics as metrics
from functions.media.picture import Picture
from functions.modulation.waveforms import Profile
from functions.hardware.rf_test import run_rf_test

ROOT = Path(__file__).resolve().parent
WEB = ROOT.parent / "frontend"
MEDIA = WEB / "media"


def preview(tiles, chunks, pic=Picture()):
    image = io.BytesIO()
    pic.rebuild(tiles).save(image, format="PNG")
    pcm = team1.rebuild_audio(chunks)
    sound = io.BytesIO()
    with wave.open(sound, "wb") as stream:
        stream.setparams((1, 1, 8000, 0, "NONE", "NONE"))
        stream.writeframes(pcm)
    def encode(buffer):
        return base64.b64encode(buffer.getvalue()).decode()
    return dict(image=encode(image), audio=encode(sound), tiles=len(tiles), total=pic.count, width=pic.width, height=pic.height, color=bool(pic.color),
                missing=metrics.missing_speech_ms(chunks))


def compare(media, snr, offset, progress=None, profile=Profile(), pic=Picture()):
    results = []
    for mode in ("uncoded", "conv"):
        rng = np.random.default_rng([1, int(round(snr * 1000)) % (2**32)])
        row = metrics.measured_transfer(media, snr, mode, rng, offset, progress, profile)
        item = preview(row["good_tiles"], row["good_chunks"], pic)
        item.update(rate=profile.rate, modulation=profile.modulation, baud=profile.baud)
        for key in ("packets_delivered", "packet_error_rate", "ber",
                    "media_airtime_s", "useful_rate_bps", "crc_failures"):
            item[key] = row[key] if math.isfinite(row[key]) else None
        results.append(item)
    return results


lock = threading.Lock()
state = dict(busy=False)
stop = threading.Event()


def update(**changes):
    with lock:
        state.update(changes)


def source(data, pic=None):
    photo = io.BytesIO(base64.b64decode(data["image"])) if data.get("image") else MEDIA / "myphoto.jpeg"
    pcm = base64.b64decode(data["pcm"]) if data.get("pcm") else team1.read_wav(MEDIA / "speech.wav")
    return (pic.split(photo) if pic else team1.split_image(photo)), team1.split_audio(pcm)


def progress(mode, n, total=221):
    if stop.is_set():
        raise RuntimeError("Comparison stopped.")
    name = "Uncoded" if mode == "uncoded" else "Coded"
    detail = "PAGE" if n == 1 else f"{min(n-1, total)} / {total} packets"
    update(message=f"{name} · {detail}", percent=((total+2)*metrics.MODE_ID[mode]+n)*100//(2*(total+2)))


def work(data):
    try:
        profile = Profile(data.get("modulation", "BPSK"), data.get("rate", "1/2"), int(data.get("baud", 100000)))
        pic = Picture(int(data.get("width", 128)), int(data.get("height", 128)), data.get("color", False))
        tiles, chunks = source(data, pic if "width" in data else None)
        total = len(tiles) + len(chunks)
        snr, offset = int(data["snr"]), int(data["offset"])
        if not -5 <= snr <= 35 or abs(offset) > 10000:
            raise ValueError("Channel settings outside range")
        media = [(kind, i, payload) for kind, parts in (("IMAGE", tiles), ("AUDIO", chunks))
                 for i, payload in parts.items()]
        result = compare(media, snr, offset, lambda mode, n: progress(mode, n, total), profile, pic)
        update(busy=False, message=f"Completed · {snr} dB · {offset/1000:g} kHz", percent=100, result=result)
    except Exception as exc:
        update(busy=False, error=str(exc), percent=0)


rf_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value, mime="application/json", status=200):
        body = value if isinstance(value, bytes) else json.dumps(value, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.send_error(403)
        if self.path == "/state":
            with lock:
                snapshot = state.copy()
            return self.reply(snapshot)
        if self.path == "/campus.jpg":
            return self.reply((MEDIA/"myphoto.jpeg").read_bytes(), "image/jpeg")
        if self.path == "/source":
            return self.reply(preview(*source({})))
        path = "index.html" if self.path == "/" else self.path[1:]
        types = {"index.html":"text/html", "app.js":"text/javascript", "style.css":"text/css",
                 "example.json":"application/json", "color.json":"application/json", "rf.js":"text/javascript"}
        if path not in types:
            return self.send_error(404)
        self.reply((WEB / path).read_bytes(), types[path]+"; charset=utf-8")

    def do_POST(self):
        if self.headers.get("Origin") != "http://" + self.server.host or self.headers.get("Host") != self.server.host:
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 1800000:
                raise ValueError("Invalid upload size")
            data = json.loads(self.rfile.read(size))
            if self.path == "/rf":
                if not rf_lock.acquire(blocking=False):
                    return self.reply(dict(error="An RF test is already running."), status=409)
                try:
                    return self.reply(run_rf_test(data))
                except (RuntimeError, OSError, ImportError) as exc:
                    return self.reply(dict(error=str(exc)), status=503)
                finally:
                    rf_lock.release()
            if self.path == "/stop":
                stop.set()
                return self.reply({})
            if self.path != "/start" or data["role"] != "simulate":
                return self.send_error(400)
            with lock:
                if state["busy"]:
                    return self.reply(dict(error="A transfer is already running."), status=409)
                state.clear()
                state.update(busy=True, role=data["role"], message="Preparing", percent=0)
                stop.clear()
            threading.Thread(target=work, args=(data,), daemon=True).start()
            self.reply({})
        except (ValueError, KeyError, TypeError) as exc:
            self.reply(dict(error=str(exc)), status=400)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.host = f"127.0.0.1:{server.server_port}"
        url = "http://" + server.host
        print("Pluto Lab", url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
