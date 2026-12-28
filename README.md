# Audio a Texto

App web local que sube un vídeo (o un audio), le extrae el audio con `ffmpeg` y lo transcribe a texto con `faster-whisper` (Whisper de OpenAI). Todo ocurre en tu ordenador: los archivos no salen de tu equipo y, después de la primera descarga del modelo, funciona sin internet.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue) ![ffmpeg](https://img.shields.io/badge/ffmpeg-requerido-green) ![Sin dependencias frontend](https://img.shields.io/badge/frontend-HTML%20%2B%20CSS%20%2B%20JS-orange)

## Qué hace

- **Subir**: arrastra o elige un vídeo (`mp4`, `mov`, `mkv`, `webm`, `avi`, `m4v`, `mpg`, `mpeg`, `ts`, `3gp`) o un audio (`mp3`, `wav`, `m4a`, `aac`, `flac`, `ogg`, `opus`, `wma`).
- **Extraer el audio**: convierte a WAV mono 16 kHz para el modelo y guarda un MP3 listo para escuchar o descargar.
- **Transcribir**: detecta el idioma automáticamente o usa el que elijas (español, inglés, francés, portugués, italiano, alemán).
- **Resultado**: texto editable, contador de palabras, reproductor del audio extraído y descargas en `.txt`, `.srt` (con tiempos) y `.mp3`.

## Interfaz

- Página única, sin frameworks ni build: `HTML + CSS + JavaScript` servidos por un servidor propio en Python (solo biblioteca estándar).
- Barra de progreso en tres pasos (subir → extraer audio → transcribir), con porcentaje y tiempo transcurrido.
- Se adapta a escritorio y móvil.

## Requisitos

- Python 3.10 o superior
- [`ffmpeg`](https://ffmpeg.org/) disponible en el `PATH`
- Paquetes de Python: `faster-whisper` y `numpy`

```bash
python -m pip install faster-whisper numpy
```

## Cómo usarla

```bash
python servidor.py            # abre el navegador en http://127.0.0.1:8765
python servidor.py --no-abrir # sin abrir el navegador
```

En Windows también puedes hacer doble clic en `iniciar.bat`.

Opciones por variables de entorno:

| Variable | Valor por defecto | Descripción |
| --- | --- | --- |
| `PUERTO` | `8765` (o el siguiente libre) | Puerto local del servidor |
| `TRANSCRIPTOR_MODELO` | `small` | Modelo de Whisper: `tiny`, `base`, `small`, `medium`, `large-v3` |

La primera vez que se usa un modelo, `faster-whisper` lo descarga (el `small` ocupa unos 460 MB) y lo guarda en la caché de Hugging Face; las siguientes veces ya no necesita internet.

## Estructura

```
servidor.py      servidor HTTP local (solo biblioteca estándar) + API
web/index.html   interfaz
web/estilo.css   estilos
web/app.js       lógica del navegador (subida con progreso, sondeo del estado, descargas)
datos/           trabajos subidos: archivo original, audio.mp3 y resultado.json (se crea solo)
iniciar.bat      arranque con doble clic en Windows
LEEME.txt        guía rápida en texto plano
```

## API

| Método | Ruta | Descripción |
| --- | --- | --- |
| `POST` | `/api/subir` | Sube el archivo (cuerpo binario; nombre en la cabecera `X-Nombre`). Devuelve `{ id }`. |
| `POST` | `/api/procesar` | `{ id, idioma }`: empieza la extracción y la transcripción en segundo plano. |
| `GET` | `/api/estado?id=…` | Estado del trabajo: `estado`, `progreso`, `mensaje` y, al terminar, `texto`, `segmentos`, `duracion` e `idioma_detectado`. |
| `GET` | `/api/audio?id=…` | Audio extraído en MP3. |
| `GET` | `/api/descargar?id=…&formato=txt\|srt\|mp3` | Descarga el resultado o el audio. |

Los trabajos se guardan en `datos/<id>/`; se pueden borrar en cualquier momento.

## Notas

- En una laptop sin GPU el modelo `small` tarda aproximadamente 2 a 4 veces la duración del audio; con `tiny` o `base` va más rápido (algo menos preciso) y con `medium`, más lento y preciso.
- Para audios muy largos (varias horas) conviene un equipo con GPU o trocear el audio y transcribir por partes.
- `datos/` está en `.gitignore`: los archivos subidos no se versionan.
