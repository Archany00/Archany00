"""Telegram bot version of the video downloader.

Send the bot a link from YouTube, Facebook, Instagram or X (or share a video
to the bot from those apps). It shows the title and thumbnail, lets you pick a
quality (best / 720p / 480p / MP3 audio) and sends the file back in the chat.

Run:
    export TELEGRAM_BOT_TOKEN="123456:ABC..."
    python bot.py
"""

import asyncio
import logging
import os
import re
import shutil
import uuid

import yt_dlp
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# Same platforms, formats and temp folder as the web app.
from app import DOWNLOAD_DIR, MAX_TITLE_LENGTH, QUALITY_FORMATS, is_allowed_url

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("video_bot")

# Bots on the public Telegram Bot API can upload files up to 50 MB.
# If you run a local Bot API server (https://github.com/tdlib/telegram-bot-api)
# set TELEGRAM_API_URL and raise MAX_UPLOAD_MB (up to 2000).
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "50"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

URL_RE = re.compile(r"https?://\S+")

QUALITY_LABELS = {
    "best": "🎬 أفضل جودة",
    "720": "📺 720p",
    "480": "📱 480p",
    "audio": "🎵 صوت فقط (MP3)",
}

WELCOME_TEXT = (
    "👋 أهلًا بك في <b>محمل الفيديو</b>!\n\n"
    "أرسل لي رابط فيديو من:\n"
    "• يوتيوب\n• فيسبوك\n• إنستجرام\n• X (تويتر)\n\n"
    "أو اضغط «مشاركة» على أي فيديو داخل هذه التطبيقات واختر هذا البوت.\n"
    "سأعرض لك معاينة الفيديو ثم تختار الجودة وسأرسل لك الملف هنا مباشرة."
)

HELP_TEXT = (
    "📖 <b>طريقة الاستخدام</b>\n\n"
    "1. انسخ رابط الفيديو والصقه هنا (أو شارك الفيديو إلى البوت).\n"
    "2. اختر الجودة: أفضل جودة، 720p، 480p، أو صوت فقط MP3.\n"
    "3. انتظر قليلًا حتى يصلك الملف.\n\n"
    f"⚠️ الحد الأقصى لحجم الملف في تيليجرام هو {MAX_UPLOAD_MB} ميجابايت، "
    "إذا كان الفيديو أكبر جرّب جودة أقل أو الصوت فقط.\n\n"
    "استخدم البوت فقط لتحميل المحتوى الذي تملك حقوقه أو المسموح بتحميله."
)


def format_duration(seconds) -> str:
    if not seconds and seconds != 0:
        return ""
    seconds = int(seconds)
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def extract_url(text: str) -> str:
    """Shared posts often contain extra text, so pull the first link out."""
    match = URL_RE.search(text or "")
    return match.group(0).rstrip(").,،") if match else ""


def fetch_info(url: str) -> dict:
    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(url, download=False)


def download_video(url: str, quality: str, job_dir: str) -> str:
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
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
        ]
    else:
        ydl_opts["merge_output_format"] = "mp4"

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    files = [f for f in os.listdir(job_dir) if os.path.isfile(os.path.join(job_dir, f))]
    if not files:
        raise RuntimeError("لم يتم العثور على الملف بعد التحميل")
    return os.path.join(job_dir, files[0])


def quality_keyboard(key: str) -> InlineKeyboardMarkup:
    b = lambda q: InlineKeyboardButton(QUALITY_LABELS[q], callback_data=f"dl:{key}:{q}")
    return InlineKeyboardMarkup([[b("best")], [b("720"), b("480")], [b("audio")]])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_html(WELCOME_TEXT)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_html(HELP_TEXT)


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    url = extract_url(message.text or message.caption or "")

    if not url:
        await message.reply_text("الرجاء إرسال رابط الفيديو 🔗")
        return
    if not is_allowed_url(url):
        await message.reply_text("❌ الرابط غير مدعوم. المنصات المدعومة: يوتيوب، فيسبوك، إنستجرام، X")
        return

    status = await message.reply_text("⏳ جارِ جلب بيانات الفيديو...")
    await context.bot.send_chat_action(message.chat_id, ChatAction.TYPING)

    try:
        info = await asyncio.to_thread(fetch_info, url)
    except Exception as exc:
        log.warning("info failed for %s: %s", url, exc)
        await status.edit_text(f"❌ تعذر جلب بيانات الفيديو:\n{exc}")
        return

    # Callback data is limited to 64 bytes, so keep the URL server-side.
    key = uuid.uuid4().hex[:12]
    context.bot_data.setdefault("links", {})[key] = url

    meta = [p for p in (info.get("uploader"), format_duration(info.get("duration")), info.get("extractor_key")) if p]
    caption = f"🎞 <b>{escape(info.get('title') or 'بدون عنوان')}</b>"
    if meta:
        caption += "\n" + escape(" · ".join(meta))
    caption += "\n\nاختر الجودة:"

    thumb = info.get("thumbnail")
    await status.delete()
    if thumb:
        try:
            await message.reply_photo(thumb, caption=caption, parse_mode="HTML", reply_markup=quality_keyboard(key))
            return
        except TelegramError:
            pass  # Telegram could not fetch the thumbnail; fall back to text.
    await message.reply_html(caption, reply_markup=quality_keyboard(key))


async def edit_status(query, text: str) -> None:
    try:
        if query.message.photo:
            await query.edit_message_caption(caption=text, parse_mode="HTML")
        else:
            await query.edit_message_text(text, parse_mode="HTML")
    except TelegramError:
        pass


async def handle_quality(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    _, key, quality = query.data.split(":", 2)
    url = context.bot_data.get("links", {}).get(key)
    if not url or quality not in QUALITY_FORMATS:
        await edit_status(query, "⌛ انتهت صلاحية هذا الطلب، أرسل الرابط مرة أخرى.")
        return

    title_line = (query.message.caption_html or query.message.text_html or "").split("\n")[0]
    await edit_status(query, f"{title_line}\n\n⬇️ جارِ التحميل ({QUALITY_LABELS[quality]})...")

    chat_id = query.message.chat_id
    upload_action = ChatAction.UPLOAD_VOICE if quality == "audio" else ChatAction.UPLOAD_VIDEO
    await context.bot.send_chat_action(chat_id, upload_action)

    job_dir = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex)
    os.makedirs(job_dir, exist_ok=True)
    try:
        try:
            file_path = await asyncio.to_thread(download_video, url, quality, job_dir)
        except Exception as exc:
            log.warning("download failed for %s: %s", url, exc)
            await edit_status(query, f"{title_line}\n\n❌ فشل تحميل الفيديو:\n{escape(str(exc))}")
            return

        size = os.path.getsize(file_path)
        if size > MAX_UPLOAD_BYTES:
            await edit_status(
                query,
                f"{title_line}\n\n⚠️ حجم الملف ({size / 1024 / 1024:.1f} ميجابايت) أكبر من الحد المسموح "
                f"في تيليجرام ({MAX_UPLOAD_MB} ميجابايت). جرّب جودة أقل أو الصوت فقط.",
            )
            await query.edit_message_reply_markup(reply_markup=quality_keyboard(key))
            return

        await edit_status(query, f"{title_line}\n\n📤 جارِ الإرسال...")
        await context.bot.send_chat_action(chat_id, upload_action)
        name = os.path.basename(file_path)
        with open(file_path, "rb") as f:
            if quality == "audio":
                await context.bot.send_audio(chat_id, f, filename=name, title=os.path.splitext(name)[0])
            else:
                await context.bot.send_video(chat_id, f, filename=name, supports_streaming=True)
        await edit_status(query, f"{title_line}\n\n✅ تم التحميل بنجاح!")
    except TelegramError as exc:
        log.warning("upload failed for %s: %s", url, exc)
        await edit_status(query, f"{title_line}\n\n❌ تعذر إرسال الملف: {escape(str(exc))}")
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set the TELEGRAM_BOT_TOKEN environment variable (get one from @BotFather).")

    builder = (
        Application.builder()
        .token(token)
        .concurrent_updates(True)
        .read_timeout(120)
        .write_timeout(600)
        .media_write_timeout(600)
    )
    api_url = os.environ.get("TELEGRAM_API_URL")  # e.g. http://localhost:8081/bot
    if api_url:
        builder = builder.base_url(api_url).local_mode(True)
    application = builder.build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(CallbackQueryHandler(handle_quality, pattern=r"^dl:"))
    application.add_handler(MessageHandler((filters.TEXT | filters.CAPTION) & ~filters.COMMAND, handle_link))

    log.info("Bot is running...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
