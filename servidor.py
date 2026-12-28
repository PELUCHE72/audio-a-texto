# -*- coding: utf-8 -*-
"""Audio a Texto: app local que sube un vídeo, extrae su audio con ffmpeg y lo pasa a texto con faster-whisper.

Uso:  python servidor.py            (abre el navegador en http://127.0.0.1:8765)
      python servidor.py --no-abrir (no abre el navegador)
"""
import json
import math
import os
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
import wave
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote, quote

RAIZ = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(RAIZ, "web")
DATOS = os.path.join(RAIZ, "datos")
os.makedirs(DATOS, exist_ok=True)

MODELO = os.environ.get("TRANSCRIPTOR_MODELO", "small")
EXT_OK = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpg", ".mpeg", ".ts", ".3gp",
          ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
IDIOMAS_OK = {"auto", "es", "en", "fr", "pt", "it", "de"}
NOMBRE_IDIOMA = {"es": "español", "en": "inglés", "fr": "francés", "pt": "portugués", "it": "italiano", "de": "alemán"}

trabajos = {}          # id -> dict de estado
candado = threading.Lock()
modelo = None          # WhisperModel cargado una sola vez
candado_modelo = threading.Lock()


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def carpeta(jid):
    return os.path.join(DATOS, jid)


def guardar_resultado(jid, datos):
    ruta = os.path.join(carpeta(jid), "resultado.json")
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False)
    os.replace(tmp, ruta)


def leer_resultado(jid):
    ruta = os.path.join(carpeta(jid), "resultado.json")
    if os.path.exists(ruta):
        try:
            with open(ruta, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def estado_de(jid):
    with candado:
        t = trabajos.get(jid)
        if t:
            return dict(t)
    r = leer_resultado(jid)
    if r:
        return {"id": jid, "estado": "listo", "progreso": 1, "mensaje": "Listo",
                "texto": r.get("texto", ""), "segmentos": r.get("segmentos", []),
                "duracion": r.get("duracion", 0), "idioma": r.get("idioma", ""),
                "idioma_detectado": r.get("idioma_detectado", ""), "nombre": r.get("nombre", "")}
    return None


def cambia(jid, **kw):
    with candado:
        t = trabajos.get(jid)
        if t is not None:
            t.update(kw)


def cargar_modelo():
    global modelo
    with candado_modelo:
        if modelo is None:
            from faster_whisper import WhisperModel
            log(f"Cargando modelo '{MODELO}' (CPU, int8)...")
            modelo = WhisperModel(MODELO, device="cpu", compute_type="int8")
            log("Modelo cargado.")
        return modelo


def latido(jid, duracion):
    """Mueve la barra mientras el modelo trabaja a tramos: estima por tiempo y nunca baja."""
    t0 = time.time()
    while True:
        with candado:
            t = trabajos.get(jid)
            if not t or t.get("estado") != "transcribiendo" or not t.get("latir"):
                return
            est = 0.10 + 0.84 * (1 - math.exp(-(time.time() - t0) / max(8.0, duracion * 2.2)))
            if est > t.get("progreso", 0):
                t["progreso"] = min(0.94, est)
        time.sleep(0.5)


def fmt_srt(seg):
    def f(x):
        x = max(0, x)
        h = int(x // 3600); m = int((x % 3600) // 60); s = int(x % 60); ms = int(round((x - int(x)) * 1000))
        if ms == 1000:
            ms = 0; s += 1
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return f"{f(seg['ini'])} --> {f(seg['fin'])}"


def procesar(jid, idioma):
    c = carpeta(jid)
    entradas = [f for f in os.listdir(c) if f.startswith("entrada.")]
    if not entradas:
        cambia(jid, estado="error", mensaje="No se encontró el archivo subido.")
        return
    entrada = os.path.join(c, entradas[0])
    wav = os.path.join(c, "audio16.wav")
    mp3 = os.path.join(c, "audio.mp3")
    try:
        # 1) extraer audio
        cambia(jid, estado="extrayendo", progreso=0.02, mensaje="Extrayendo el audio del vídeo...")
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", entrada, "-vn", "-ac", "1", "-ar", "16000", wav],
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(wav):
            raise RuntimeError("No se pudo extraer el audio. ¿El archivo tiene sonido? " + (r.stderr or "").strip()[:300])
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", entrada, "-vn", "-c:a", "libmp3lame", "-q:a", "2", mp3],
                       capture_output=True, text=True)
        if not os.path.exists(mp3):
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", entrada, "-vn", "-b:a", "160k", mp3], capture_output=True)

        with wave.open(wav, "rb") as w:
            sr = w.getframerate(); nch = w.getnchannels(); n = w.getnframes()
            crudo = w.readframes(n)
        import numpy as np
        audio = np.frombuffer(crudo, dtype=np.int16).astype(np.float32) / 32768.0
        if nch > 1:
            audio = audio.reshape(-1, nch).mean(axis=1)
        duracion = len(audio) / float(sr)
        if duracion < 0.2:
            raise RuntimeError("El audio es demasiado corto o está vacío.")

        # 2) transcribir
        cambia(jid, estado="transcribiendo", progreso=0.06, duracion=duracion,
               mensaje="Cargando el modelo de voz (la primera vez tarda más)...")
        m = cargar_modelo()
        cambia(jid, mensaje="Transcribiendo...", latir=True)
        threading.Thread(target=latido, args=(jid, duracion), daemon=True).start()
        kw = dict(vad_filter=True, beam_size=5, condition_on_previous_text=True)
        if idioma != "auto":
            kw["language"] = idioma
        segmentos_iter, info = m.transcribe(audio, **kw)
        segmentos = []
        for s in segmentos_iter:
            txt = (s.text or "").strip()
            if txt:
                segmentos.append({"ini": round(float(s.start), 2), "fin": round(float(s.end), 2), "texto": txt})
            p = 0.08 + 0.88 * min(1.0, (float(s.end) / max(duracion, 0.01)))
            with candado:
                t = trabajos.get(jid)
                if t is not None and p > t.get("progreso", 0):
                    t["progreso"] = min(0.97, p)
        cambia(jid, latir=False)

        texto = " ".join(s["texto"] for s in segmentos).strip()
        idioma_det = getattr(info, "language", "") or ""
        datos = {"id": jid, "nombre": "", "texto": texto, "segmentos": segmentos, "duracion": round(duracion, 2),
                 "idioma": idioma, "idioma_detectado": idioma_det}
        with candado:
            nombre = trabajos.get(jid, {}).get("nombre", "")
        datos["nombre"] = nombre
        guardar_resultado(jid, datos)
        for f in (wav,):
            try:
                os.remove(f)
            except OSError:
                pass
        cambia(jid, estado="listo", progreso=1, mensaje="Listo", texto=texto, segmentos=segmentos,
               duracion=round(duracion, 2), idioma_detectado=idioma_det)
        log(f"Trabajo {jid[:8]} listo: {len(segmentos)} frases, {len(texto.split())} palabras, audio {duracion:.1f} s")
    except Exception as e:
        log(f"ERROR en trabajo {jid[:8]}: {e}")
        cambia(jid, estado="error", mensaje=str(e), latir=False)


class Manejador(BaseHTTPRequestHandler):
    server_version = "AudioATexto/1.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, codigo=200):
        cuerpo = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _archivo(self, ruta, tipo, descarga=None):
        if not os.path.isfile(ruta):
            self.send_error(404, "No encontrado")
            return
        tam = os.path.getsize(ruta)
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(tam))
        self.send_header("Accept-Ranges", "bytes")
        if descarga:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(descarga)}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(ruta, "rb") as f:
            while True:
                b = f.read(1024 * 256)
                if not b:
                    break
                self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        ruta = u.path
        q = parse_qs(u.query)
        if ruta == "/" or ruta == "/index.html":
            return self._archivo(os.path.join(WEB, "index.html"), "text/html; charset=utf-8")
        if ruta == "/estilo.css":
            return self._archivo(os.path.join(WEB, "estilo.css"), "text/css; charset=utf-8")
        if ruta == "/app.js":
            return self._archivo(os.path.join(WEB, "app.js"), "text/javascript; charset=utf-8")
        if ruta == "/api/estado":
            jid = (q.get("id") or [""])[0]
            if not re.fullmatch(r"[0-9a-f]{32}", jid):
                return self._json({"error": "id no válido"}, 400)
            e = estado_de(jid)
            if not e:
                return self._json({"error": "trabajo no encontrado"}, 404)
            e.pop("error", None)
            return self._json(e)
        if ruta == "/api/audio":
            c = self._trabajo(q)
            if not c:
                return
            return self._archivo(os.path.join(c, "audio.mp3"), "audio/mpeg")
        if ruta == "/api/descargar":
            c = self._trabajo(q)
            if not c:
                return
            r = leer_resultado(os.path.basename(c)) or {}
            base = os.path.splitext(os.path.basename(r.get("nombre") or "transcripcion"))[0] or "transcripcion"
            formato = (q.get("formato") or ["txt"])[0]
            if formato == "txt":
                cuerpo = (r.get("texto") or "") + "\n"
                return self._texto(cuerpo, "text/plain; charset=utf-8", base + ".txt")
            if formato == "srt":
                lineas = []
                for i, s in enumerate(r.get("segmentos") or [], 1):
                    lineas += [str(i), fmt_srt(s), s["texto"], ""]
                return self._texto("\n".join(lineas), "application/x-subrip; charset=utf-8", base + ".srt")
            if formato == "mp3":
                return self._archivo(os.path.join(c, "audio.mp3"), "audio/mpeg", base + ".mp3")
            return self._json({"error": "formato no válido"}, 400)
        self.send_error(404, "No encontrado")

    def _trabajo(self, q):
        jid = (q.get("id") or [""])[0]
        if not re.fullmatch(r"[0-9a-f]{32}", jid):
            self.send_error(400, "id no válido")
            return None
        return carpeta(jid)

    def _texto(self, texto, tipo, nombre):
        cuerpo = texto.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(nombre)}")
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/subir":
            self._subir()
        elif u.path == "/api/procesar":
            self._procesar()
        else:
            self.send_error(404, "No encontrado")

    def _subir(self):
        nombre = unquote(self.headers.get("X-Nombre", "video"))
        nombre = os.path.basename(nombre.replace("\\", "/"))[:120] or "video"
        ext = os.path.splitext(nombre)[1].lower()
        if ext not in EXT_OK:
            return self._json({"error": "Formato no admitido (" + (ext or "sin extensión") + "). Usa MP4, MOV, MKV, WEBM, AVI, MP3, WAV, M4A..."}, 400)
        try:
            largo = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            largo = 0
        if largo <= 0:
            return self._json({"error": "Archivo vacío"}, 400)
        if largo > 6 * 1024 ** 3:
            return self._json({"error": "El archivo pasa de 6 GB"}, 413)
        jid = uuid.uuid4().hex
        c = carpeta(jid)
        os.makedirs(c, exist_ok=True)
        destino = os.path.join(c, "entrada" + ext)
        quedan = largo
        try:
            with open(destino, "wb") as f:
                while quedan > 0:
                    b = self.rfile.read(min(1024 * 1024, quedan))
                    if not b:
                        break
                    f.write(b)
                    quedan -= len(b)
        except Exception as e:
            return self._json({"error": "Fallo al recibir el archivo: " + str(e)}, 500)
        if quedan > 0:
            return self._json({"error": "La subida se cortó antes de terminar"}, 400)
        with candado:
            trabajos[jid] = {"id": jid, "nombre": nombre, "estado": "subido", "progreso": 0,
                             "mensaje": "Archivo recibido", "tamano": largo, "creado": time.time()}
        log(f"Subido {nombre} ({largo / 1048576:.1f} MB) -> {jid[:8]}")
        return self._json({"id": jid, "nombre": nombre, "tamano": largo})

    def _procesar(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        try:
            cuerpo = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "Petición no válida"}, 400)
        jid = str(cuerpo.get("id", ""))
        idioma = str(cuerpo.get("idioma", "auto"))
        if not re.fullmatch(r"[0-9a-f]{32}", jid) or not os.path.isdir(carpeta(jid)):
            return self._json({"error": "Trabajo no encontrado"}, 404)
        if idioma not in IDIOMAS_OK:
            idioma = "auto"
        with candado:
            t = trabajos.get(jid)
            if t is None:
                return self._json({"error": "Trabajo no encontrado"}, 404)
            if t.get("estado") in ("extrayendo", "transcribiendo"):
                return self._json({"ok": True, "estado": t["estado"]})
            t.update(estado="extrayendo", progreso=0.01, mensaje="Extrayendo el audio del vídeo...")
        h = threading.Thread(target=procesar, args=(jid, idioma), daemon=True)
        h.start()
        return self._json({"ok": True, "estado": "extrayendo"})


def puerto_libre(inicio=8765):
    for p in range(inicio, inicio + 30):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            pass
        finally:
            s.close()
    return inicio


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    puerto = int(os.environ.get("PUERTO", "0")) or puerto_libre(8765)
    srv = ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
    srv.daemon_threads = True
    url = f"http://127.0.0.1:{puerto}"
    print("=" * 52)
    print("  AUDIO A TEXTO  ·  app local")
    print("=" * 52)
    print(f"  Abre en el navegador:  {url}")
    print(f"  Modelo de voz: {MODELO} (faster-whisper, CPU)")
    print("  Para parar la app: pulsa Ctrl+C en esta ventana")
    print("=" * 52, flush=True)
    if "--no-abrir" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando la app...")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
