import os, json, uuid, threading, time, re, subprocess
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
from flask import Flask, render_template, request, jsonify, Response, send_from_directory
import yt_dlp

def sanitize_url(url):
    parsed = urlparse(url)
    if 'youtube.com' in parsed.netloc or 'youtu.be' in parsed.netloc:
        if parsed.netloc == 'youtu.be':
            vid = parsed.path.lstrip('/').split('?')[0]
        else:
            qs = parse_qs(parsed.query)
            vid = qs.get('v', [None])[0]
        if vid:
            return urlunparse(('https', 'www.youtube.com', '/watch', '', urlencode([('v', vid)]), ''))
    return url

app = Flask(__name__)
app.config['DOWNLOAD_FOLDER'] = os.path.join(os.path.dirname(__file__), 'downloads')
os.makedirs(app.config['DOWNLOAD_FOLDER'], exist_ok=True)

jobs = {}
events = {}
locks = {}

FFMPEG = r"C:\Users\Zino Pro\ffmpeg\ffmpeg-8.1.1-essentials_build\bin\ffmpeg.exe"

YT_OPTS = {
    'extractor_args': {'youtube': {'client': ['android', 'web', 'ios', 'tv', 'mweb', 'android_music', 'android_testsuite']}},
    'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'extract_flat': False,
    'ignore_no_formats_error': True,
}

COOKIES_FILE = os.path.join(os.path.dirname(__file__), 'cookies.txt')
if os.path.isfile(COOKIES_FILE):
    YT_OPTS['cookiefile'] = COOKIES_FILE

def clean_title(title):
    name = title.replace(' ', '_')
    name = re.sub(r'[<>:"/\\|?*]', '', name)
    name = re.sub(r'_+', '_', name)
    name = name.strip('._')[:100]
    return name

def parse_pct(raw):
    nums = re.findall(r'[\d.]+', raw.replace('%', ''))
    return float(nums[-1]) if nums else 0

def run_one_mp3(url, job_id, fid):
    lock = locks.get(fid, threading.Lock())

    def hook(d):
        if d['status'] == 'downloading':
            pct = parse_pct(d.get('_percent_str', '0'))
            with lock:
                if fid in events:
                    events[fid].append(json.dumps({'type': 'progress', 'pct': pct, 'job': job_id}))
        elif d['status'] == 'finished':
            with lock:
                if fid in events:
                    events[fid].append(json.dumps({'type': 'converting', 'job': job_id}))

    opts = {
        'format': 'bestaudio/best',
        'outtmpl': os.path.join(app.config['DOWNLOAD_FOLDER'], f'{job_id}_%(title)s.%(ext)s'),
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '0'}],
        'ffmpeg_location': FFMPEG,
        'progress_hooks': [hook],
        'quiet': True, 'no_warnings': True, 'socket_timeout': 30, 'retries': 3,
        **YT_OPTS,
    }

    with lock:
        jobs[job_id]['status'] = 'processing'
        if fid in events:
            events[fid].append(json.dumps({'type': 'processing', 'job': job_id}))

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get('title', 'audio')

        fname = f'{job_id}_{clean_title(title)}.mp3'
        for f in os.listdir(app.config['DOWNLOAD_FOLDER']):
            if f.startswith(job_id) and f.endswith('.mp3') and f != fname:
                os.rename(os.path.join(app.config['DOWNLOAD_FOLDER'], f), os.path.join(app.config['DOWNLOAD_FOLDER'], fname))
                break

        with lock:
            jobs[job_id].update({'file': fname, 'title': title, 'status': 'done'})
            if fid in events:
                events[fid].append(json.dumps({'type': 'done', 'file': fname, 'title': title, 'job': job_id, 'file_type': 'audio/mpeg'}))
    except Exception as e:
        with lock:
            jobs[job_id].update({'status': 'error', 'error': str(e)})
            if fid in events:
                events[fid].append(json.dumps({'type': 'error', 'msg': str(e), 'job': job_id}))


def run_one_mp4(url, job_id, fid):
    lock = locks.get(fid, threading.Lock())

    def hook(d):
        if d['status'] == 'downloading':
            pct = parse_pct(d.get('_percent_str', '0'))
            with lock:
                if fid in events:
                    events[fid].append(json.dumps({'type': 'progress', 'pct': pct, 'job': job_id}))
        elif d['status'] == 'finished':
            with lock:
                if fid in events:
                    events[fid].append(json.dumps({'type': 'converting', 'job': job_id}))

    with lock:
        jobs[job_id]['status'] = 'processing'
        if fid in events:
            events[fid].append(json.dumps({'type': 'processing', 'job': job_id}))

    fname = None
    mp4_file = None

    try:
        info_base = None
        with yt_dlp.YoutubeDL({'quiet': True, **YT_OPTS}) as ydl:
            info_base = ydl.extract_info(url, download=False)
        title = info_base.get('title', 'video')
        fname = f'{job_id}_{clean_title(title)}.mp4'
        mp4_file = os.path.join(app.config['DOWNLOAD_FOLDER'], fname)

        # Try 1: download compatible format (H.264 + AAC) — direct MP4, no convert
        compatible_opts = {
            'format': 'bestvideo[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a][acodec^=mp4a]/best[ext=mp4][vcodec^=avc1][acodec^=mp4a]',
            'outtmpl': os.path.join(app.config['DOWNLOAD_FOLDER'], f'{job_id}_%(title)s.compat.%(ext)s'),
            'merge_output_format': 'mp4',
            'ffmpeg_location': FFMPEG,
            'progress_hooks': [hook],
            'quiet': True, 'no_warnings': True, 'socket_timeout': 30, 'retries': 3,
            **YT_OPTS,
        }
        try:
            with yt_dlp.YoutubeDL(compatible_opts) as ydl:
                ydl.extract_info(url, download=True)
            for f in os.listdir(app.config['DOWNLOAD_FOLDER']):
                if f.startswith(job_id) and '.compat.' in f and f.endswith('.mp4'):
                    os.rename(os.path.join(app.config['DOWNLOAD_FOLDER'], f), mp4_file)
                    break
        except Exception:
            pass

        if os.path.isfile(mp4_file) and os.path.getsize(mp4_file) > 1000:
            with lock:
                jobs[job_id].update({'file': fname, 'title': title, 'status': 'done'})
                if fid in events:
                    events[fid].append(json.dumps({'type': 'done', 'file': fname, 'title': title, 'job': job_id, 'file_type': 'video/mp4'}))
            return

        # Try 2: best quality + re-encode to H.264/AAC
        with lock:
            if fid in events:
                events[fid].append(json.dumps({'type': 'converting', 'job': job_id}))

        high_opts = {
            'format': 'bv*+ba*',
            'outtmpl': os.path.join(app.config['DOWNLOAD_FOLDER'], f'{job_id}_%(title)s.%(ext)s'),
            'merge_output_format': 'mkv',
            'ffmpeg_location': FFMPEG,
            'progress_hooks': [hook],
            'quiet': True, 'no_warnings': True, 'socket_timeout': 30, 'retries': 3,
            **YT_OPTS,
        }
        with yt_dlp.YoutubeDL(high_opts) as ydl:
            ydl.extract_info(url, download=True)

        mkv_file = None
        for f in os.listdir(app.config['DOWNLOAD_FOLDER']):
            if f.startswith(job_id) and not '.compat.' in f and f.endswith('.mkv'):
                mkv_file = os.path.join(app.config['DOWNLOAD_FOLDER'], f)
                break

        if mkv_file:
            subprocess.run(
                [FFMPEG, '-i', mkv_file,
                 '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
                 '-c:a', 'aac', '-b:a', '128k',
                 '-movflags', '+faststart', '-y', mp4_file],
                capture_output=True, text=True
            )
            os.remove(mkv_file)

        if not os.path.isfile(mp4_file):
            raise Exception('Failed to create MP4 file')

        with lock:
            jobs[job_id].update({'file': fname, 'title': title, 'status': 'done'})
            if fid in events:
                events[fid].append(json.dumps({'type': 'done', 'file': fname, 'title': title, 'job': job_id, 'file_type': 'video/mp4'}))
    except Exception as e:
        with lock:
            jobs[job_id].update({'status': 'error', 'error': str(e)})
            if fid in events:
                events[fid].append(json.dumps({'type': 'error', 'msg': str(e), 'job': job_id}))


def run_one_transcript(url, job_id, fid):
    lock = locks.get(fid, threading.Lock())

    with lock:
        jobs[job_id]['status'] = 'processing'
        if fid in events:
            events[fid].append(json.dumps({'type': 'processing', 'job': job_id}))

    def extract_text_from_vtt():
        for f in sorted(os.listdir(app.config['DOWNLOAD_FOLDER'])):
            if f.startswith(job_id) and f.endswith('.vtt'):
                vtt_path = os.path.join(app.config['DOWNLOAD_FOLDER'], f)
                with open(vtt_path, 'r', encoding='utf-8', errors='replace') as fh:
                    raw = fh.read()
                lines = []
                for line in raw.split('\n'):
                    line = line.strip()
                    if not line or line.startswith('WEBVTT') or line.startswith('Kind:') or line.startswith('Language:') or '-->' in line or line.isdigit():
                        continue
                    lines.append(line)
                text = '\n'.join(lines).strip()
                if text:
                    return text
        return None

    def transcribe_with_stt():
        try:
            import speech_recognition as sr
            from pydub import AudioSegment
        except ImportError:
            raise Exception('pip install SpeechRecognition pydub')

        with lock:
            if fid in events:
                events[fid].append(json.dumps({'type': 'converting', 'job': job_id}))

        audio_opts = {
            'format': 'bestaudio',
            'outtmpl': os.path.join(app.config['DOWNLOAD_FOLDER'], f'{job_id}_stt_raw.%(ext)s'),
            'ffmpeg_location': FFMPEG,
            'quiet': True, 'no_warnings': True, 'socket_timeout': 30, 'retries': 3,
            **YT_OPTS,
        }
        with yt_dlp.YoutubeDL(audio_opts) as ydl:
            ydl.extract_info(url, download=True)

        raw_file = None
        for f in os.listdir(app.config['DOWNLOAD_FOLDER']):
            if f.startswith(f'{job_id}_stt_raw'):
                raw_file = os.path.join(app.config['DOWNLOAD_FOLDER'], f)
                break
        if not raw_file:
            raise Exception('Could not download audio')

        wav_path = os.path.join(app.config['DOWNLOAD_FOLDER'], f'{job_id}_stt.wav')
        audio = AudioSegment.from_file(raw_file)
        audio.export(wav_path, format='wav')
        os.remove(raw_file)

        recognizer = sr.Recognizer()
        duration_ms = len(audio)
        chunk_ms = 55 * 1000
        full_text = []
        langs = ['fr-FR', 'en-US', 'es-ES', 'de-DE', 'pt-BR', 'it-IT', 'nl-NL']

        for start_ms in range(0, duration_ms, chunk_ms):
            end_ms = min(start_ms + chunk_ms, duration_ms)
            chunk = audio[start_ms:end_ms]
            chunk_path = os.path.join(app.config['DOWNLOAD_FOLDER'], f'{job_id}_chunk.wav')
            chunk.export(chunk_path, format='wav')
            text = None
            with sr.AudioFile(chunk_path) as src:
                audio_data = recognizer.record(src)
                for lang in langs:
                    try:
                        t = recognizer.recognize_google(audio_data, language=lang)
                        if t.strip():
                            text = t.strip()
                            break
                    except sr.UnknownValueError:
                        continue
                    except sr.RequestError as e:
                        raise Exception(f'Speech recognition error: {e}')
            if text:
                full_text.append(text)
            if os.path.exists(chunk_path):
                os.remove(chunk_path)

        if os.path.exists(wav_path):
            os.remove(wav_path)

        result = '\n\n'.join(full_text).strip()
        if not result:
            raise Exception('Aucune parole détectée dans cette vidéo (musique ou bruit seul)')
        return result

    def download_subs():
        sub_opts = {
            'format': 'worstaudio/worst',
            'writesubtitles': True,
            'writeautomaticsubs': True,
            'subtitleslangs': ['en', 'fr', 'es', 'de', 'pt', 'it', 'nl', 'ja', 'ko', 'zh-Hans', 'ar', 'ru'],
            'subtitlesformat': 'vtt',
            'outtmpl': os.path.join(app.config['DOWNLOAD_FOLDER'], f'{job_id}_%(title)s.%(ext)s'),
            'ffmpeg_location': FFMPEG,
            'quiet': True, 'no_warnings': True, 'socket_timeout': 30, 'retries': 3,
            **YT_OPTS,
        }
        with yt_dlp.YoutubeDL(sub_opts) as ydl:
            ydl.extract_info(url, download=True)

    try:
        info = None
        with yt_dlp.YoutubeDL({'quiet': True, **YT_OPTS}) as ydl:
            info = ydl.extract_info(url, download=False)
        title = info.get('title', 'transcript')

        has_subs = bool(info.get('subtitles') or info.get('automatic_captions'))
        sub_text = None

        if has_subs:
            download_subs()
            sub_text = extract_text_from_vtt()
            for f2 in list(os.listdir(app.config['DOWNLOAD_FOLDER'])):
                if f2.startswith(job_id):
                    try:
                        os.remove(os.path.join(app.config['DOWNLOAD_FOLDER'], f2))
                    except OSError:
                        pass

        if not sub_text:
            sub_text = transcribe_with_stt()

        txt_fname = f'{job_id}_{clean_title(title)}.txt'
        txt_path = os.path.join(app.config['DOWNLOAD_FOLDER'], txt_fname)
        with open(txt_path, 'w', encoding='utf-8') as fh:
            fh.write(sub_text)

        with lock:
            jobs[job_id].update({'file': txt_fname, 'title': title, 'status': 'done'})
            if fid in events:
                events[fid].append(json.dumps({'type': 'done', 'file': txt_fname, 'title': title, 'job': job_id, 'file_type': 'text/plain'}))
    except Exception as e:
        with lock:
            jobs[job_id].update({'status': 'error', 'error': str(e)})
            if fid in events:
                events[fid].append(json.dumps({'type': 'error', 'msg': str(e), 'job': job_id}))


DISPATCH = {'mp3': run_one_mp3, 'mp4': run_one_mp4, 'transcript': run_one_transcript}

def process_queue(batch_id):
    jids = sorted(
        [k for k in jobs.keys() if k.startswith(f'{batch_id}_') and '_r' not in k],
        key=lambda x: int(x.split('_')[-1])
    )
    for jid in jids:
        if jobs.get(jid, {}).get('status') == 'cancelled':
            continue
        info = jobs[jid]
        fid = f'evt_{jid}'
        url = info['url']
        fn = DISPATCH.get(info.get('dl_type', 'mp3'), run_one_mp3)
        fn(url, jid, fid)
        time.sleep(5)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/start', methods=['POST'])
def start():
    data = request.get_json()
    urls = data.get('urls', [])
    if not urls:
        return jsonify({'error': 'No URLs provided'}), 400

    batch_id = str(uuid.uuid4())[:8]
    results = []
    for i, entry in enumerate(urls):
        if isinstance(entry, str):
            url, dl_type = entry, 'mp3'
        else:
            url = entry.get('url', '')
            dl_type = entry.get('type', 'mp3')
        clean = sanitize_url(url)
        jid = f'{batch_id}_{i}'
        fid = f'evt_{jid}'
        events[fid] = []
        locks[fid] = threading.Lock()
        jobs[jid] = {'url': clean, 'original_url': url if clean != url else None, 'dl_type': dl_type, 'status': 'queued', 'file': None, 'title': None, 'job_id': jid, 'batch_id': batch_id}
        results.append({'job_id': jid, 'url': clean, 'type': dl_type})

    threading.Thread(target=process_queue, args=(batch_id,), daemon=True).start()
    return jsonify({'batch_id': batch_id, 'jobs': results})

@app.route('/retry', methods=['POST'])
def retry():
    data = request.get_json()
    job_id = data.get('job_id')
    if not job_id or job_id not in jobs:
        return jsonify({'error': 'Invalid job_id'}), 400

    j = jobs[job_id]
    url = j['url']
    batch_id = j.get('batch_id', job_id.rsplit('_', 1)[0])

    new_jid = f'{batch_id}_r{str(uuid.uuid4())[:4]}'
    fid = f'evt_{new_jid}'
    events[fid] = []
    locks[fid] = threading.Lock()
    jobs[new_jid] = {'url': url, 'status': 'queued', 'file': None, 'title': None, 'job_id': new_jid, 'batch_id': batch_id}

    dl_type = j.get('dl_type', 'mp3')
    jobs[new_jid]['dl_type'] = dl_type
    j['status'] = 'cancelled'

    fn = DISPATCH.get(dl_type, run_one_mp3)
    threading.Thread(target=fn, args=(url, new_jid, fid), daemon=True).start()

    return jsonify({'job_id': new_jid, 'url': url, 'type': dl_type, 'replace': job_id})

@app.route('/stream/<batch_id>')
def stream(batch_id):
    def gen():
        all_jids = [k for k in jobs.keys() if jobs[k].get('batch_id') == batch_id]
        if not all_jids:
            yield f"data: {json.dumps({'type': 'error', 'msg': 'No jobs'})}\n\n"
            return

        pending = set(all_jids)
        yield f"data: {json.dumps({'type': 'connected', 'jobs': len(all_jids)})}\n\n"

        stall_warn = {}

        while pending:
            for jid in list(pending):
                fid = f'evt_{jid}'
                lock = locks.get(fid)
                if lock:
                    with lock:
                        while events.get(fid, []):
                            yield f"data: {events[fid].pop(0)}\n\n"
                s = jobs.get(jid, {}).get('status')
                if s in ('done', 'error', 'cancelled'):
                    pending.discard(jid)
            time.sleep(0.2)

        yield f"data: {json.dumps({'type': 'complete'})}\n\n"

    return Response(gen(), mimetype='text/event-stream', headers={
        'Cache-Control': 'no-cache', 'Connection': 'keep-alive', 'X-Accel-Buffering': 'no'
    })

@app.route('/download/<path:filename>')
def download(filename):
    return send_from_directory(app.config['DOWNLOAD_FOLDER'], filename, as_attachment=True)

if __name__ == '__main__':
    app.run(debug=True, use_reloader=False, port=5001)
