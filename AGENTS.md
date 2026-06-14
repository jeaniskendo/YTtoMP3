# YTtoMP3 — Agent Context

## Tech stack
Python + Flask + Tailwind CSS CDN + Vanilla JS + yt-dlp + ffmpeg

## How to run
```powershell
cd "C:\Users\Zino Pro\Desktop\OpenCode Desktop\YTtoMP3"
python app.py
```
Opens at http://localhost:5001

## How it works
- POST /start with JSON {urls: [...]} → starts yt-dlp for each URL in background threads
- GET /stream/<batch_id> → SSE stream of progress events per job
- GET /download/<filename> → serve MP3 file
- yt-dlp downloads best audio, ffmpeg converts to MP3 (best quality)
- ffmpeg path: C:\Users\Zino Pro\ffmpeg\ffmpeg-8.1.1-essentials_build\bin (in PATH)

## Download modes
Chaque ligne d'URL a un sélecteur : **MP3** (audio), **MP4** (vidéo), **TXT** (transcription/sous-titres).

## Key known issues
- yt-dlp needs to be called as `python -m yt_dlp` not `yt-dlp` directly
- Downloaded files stored in downloads/ folder
- Port 5001 (not 5000 like KDP Blaster)
- Si YouTube bloque avec "Sign in to confirm you're not a bot", créer un fichier `cookies.txt` à la racine du projet (exporté depuis un navigateur avec l'extension Get cookies.txt). L'app le détecte automatiquement.

## Project structure
```
YTtoMP3/
├── app.py              # Flask app
├── requirements.txt    # Dependencies
├── AGENTS.md           # This file
├── templates/
│   └── index.html      # Frontend
└── downloads/          # Output MP3 files
```
