import os
import shutil
import tempfile
import threading
import time
import uuid

from flask import Flask, after_this_request, jsonify, request, send_file, send_from_directory
import yt_dlp

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DOWNLOAD_DIR = os.path.join(tempfile.gettempdir(), "video_downloader_tmp")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# Only these platforms are supported, as requested.
ALLOWED_HOSTS = (
    "youtube.com",
    "youtu.be",
    "m.youtube.com",
    "facebook.com",
    "fb.watch",
    "m.facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
)

QUALITY_FORMATS = {
    "best": "bestvideo*+bestaudio/best",
    "720": "bestvideo[height<=720]+bestaudio/best[height<=720]/best[height<=720]",
    "480": "bestvideo[height<=480]+bestaudio/best[height<=480]/best[height<=480]",
    "audio": "bestaudio/best",
}

MAX_TITLE_LENGTH = 80
JOB_TTL_SECONDS = 3600
CLEANUP_INTERVAL_SECONDS = 600
POST_SEND_DELAY_SECONDS = 5

app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="")


def is_allowed_url(url: str) -> bool:
    return any(host in url for host in ALLOWED_HOSTS)


@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/api/info", methods=["POST"])
def video_info():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()

    if not url:
        return jsonify({"error": "الرجاء إدخال رابط الفيديو"}), 400
    if not is_allowed_url(url):
        return jsonify({"error": "الرابط غير مدعوم. المنصات المدعومة: يوتيوب، فيسبوك، إنستجرام، X"}), 400

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        return jsonify({"error": f"تعذر جلب بيانات الفيديو: {exc}"}), 400

    return jsonify(
        {
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "uploader": info.get("uploader"),
            "site": info.get("extractor_key"),
        }
    )


@app.route("/api/download")
def download():
    url = (request.args.get("url") or "").strip()
    quality = request.args.get("quality", "best")

    if not url:
        return jsonify({"error": "الرجاء إدخال رابط الفيديو"}), 400
    if not is_allowed_url(url):
        return jsonify({"error": "الرابط غير مدعوم"}), 400
    if quality not in QUALITY_FORMATS:
        quality = "best"

    job_id = uuid.uuid4().hex
    job_dir = os.path.join(DOWNLOAD_DIR, job_id)
    os.makedirs(job_dir, exist_ok=True)

    out_template = os.path.join(job_dir, f"%(title).{MAX_TITLE_LENGTH}s.%(ext)s")

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "outtmpl": out_template,
        "format": QUALITY_FORMATS[quality],
    }

    if quality == "audio":
        ydl_opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]
    else:
        ydl_opts["merge_output_format"] = "mp4"

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({"error": f"فشل تحميل الفيديو: {exc}"}), 400

    files = [f for f in os.listdir(job_dir) if os.path.isfile(os.path.join(job_dir, f))]
    if not files:
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({"error": "لم يتم العثور على الملف بعد التحميل"}), 500

    file_path = os.path.join(job_dir, files[0])

    @after_this_request
    def cleanup(response):
        def _cleanup():
            time.sleep(POST_SEND_DELAY_SECONDS)
            shutil.rmtree(job_dir, ignore_errors=True)

        threading.Thread(target=_cleanup, daemon=True).start()
        return response

    return send_file(file_path, as_attachment=True, download_name=files[0])


def _purge_old_downloads():
    while True:
        now = time.time()
        try:
            for name in os.listdir(DOWNLOAD_DIR):
                path = os.path.join(DOWNLOAD_DIR, name)
                try:
                    if now - os.path.getmtime(path) > JOB_TTL_SECONDS:
                        shutil.rmtree(path, ignore_errors=True)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass
        time.sleep(CLEANUP_INTERVAL_SECONDS)


if __name__ == "__main__":
    threading.Thread(target=_purge_old_downloads, daemon=True).start()
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
