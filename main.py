"""
iMed Telegram Bot — Render.com uchun moslashtirilgan
======================================================
- Gemini 2.5 Flash (bepul) bilan chek OCR
- Render free tier da ishlaydi
- UptimeRobot bilan 24/7 ishlatish mumkin
"""
import os
import json
import logging
from threading import Thread

from flask import Flask
import google.generativeai as genai
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    filters, ContextTypes
)
import requests

# ============================================================
# SOZLAMALAR — Render "Environment" bo'limidan oladi
# ============================================================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_API_KEY     = os.getenv("GEMINI_API_KEY")
SHEETS_WEBHOOK_URL = os.getenv("SHEETS_WEBHOOK_URL")
PORT               = int(os.getenv("PORT", 10000))  # Render avtomatik beradi

# Botga ruxsat etilgan Telegram User ID lar
# Bot ishlashni boshlagach, har biri botga /myid bersa, ID lari chiqadi
ALLOWED_USERS = {
    # 123456789: {"name": "Himmatulloh", "role": "ceo"},
    # 987654321: {"name": "Arabboy",     "role": "ceo"},
    # 111111111: {"name": "Moliyachi",   "role": "finance"},
    # 222222222: {"name": "Kassir",      "role": "cashier"},
}

DEPARTMENTS = {
    "MARKETING":     ["Target", "SMM", "Dizayner", "Media syomka", "PR"],
    "HR":            ["Rekruting", "Motivatsiya", "Madaniyat", "HR KPI"],
    "ADMINISTRATIV": ["Ijara", "Kommunal", "Oziq-ovqat", "Fix oylik", "Bank", "Yo'lkira", "Konsellariya"],
    "SOTUV":         ["Sotuvchi KPI", "ROB KPI"],
    "AMORTIZATSIYA": ["Texnika", "Mebel", "Remont"],
    "O'QUV":         ["O'qituvchi"],
    "EHSON":         ["Ehson"],
}

PROJECTS = ["Kurs", "Kitob", "Ilova", "Zapusk", "Umumiy"]

# ============================================================
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
log = logging.getLogger(__name__)


# ============================================================
# FLASK — Render uchun web service (UptimeRobot ping uchun)
# ============================================================
flask_app = Flask(__name__)

@flask_app.route('/')
def home():
    return "iMed Bot ishlamoqda ✅", 200

@flask_app.route('/health')
def health():
    return {"status": "alive", "bot": "iMed Moliya"}, 200

def run_flask():
    flask_app.run(host='0.0.0.0', port=PORT)


# ============================================================
# /start
# ============================================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ALLOWED_USERS:
        await update.message.reply_text(
            f"❌ Sizga ruxsat yo'q.\n\n"
            f"Sizning Telegram ID: `{user_id}`\n"
            f"Moliyachiga shu ID ni yuboring — ruxsat berishadi.",
            parse_mode="Markdown"
        )
        return

    name = ALLOWED_USERS[user_id]["name"]
    await update.message.reply_text(
        f"👋 Salom, {name}!\n\n"
        "Men iMed moliya botiman 🤖\n\n"
        "📸 Chek/kvitansiya suratini menga yuboring\n"
        "🤖 Men AI bilan o'qib, jurnalga yozaman\n"
        "✅ Moliyachi tasdig'idan keyin rasmiy hisobga o'tadi\n\n"
        "/help — yordam\n"
        "/myid — Telegram ID ni bilish"
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 *iMed Bot — Yordam*\n\n"
        "1️⃣ Chek suratini yuboring\n"
        "2️⃣ Bot AI orqali summa va kategoriyani aniqlaydi\n"
        "3️⃣ Siz bo'lim/kategoriya/loyihani tugma bilan tasdiqlaysiz\n"
        "4️⃣ Avtomatik Google Sheets ga yoziladi\n"
        "5️⃣ Moliyachi tasdig'idan keyin rasmiy hisobga o'tadi\n\n"
        "AI: Gemini 2.5 Flash (bepul)\n"
        "Tezlik: ~10-15 soniya bir chek uchun",
        parse_mode="Markdown"
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await update.message.reply_text(
        f"📋 Sizning ma'lumotlaringiz:\n\n"
        f"ID: `{user.id}`\n"
        f"Username: @{user.username or 'yoq'}\n"
        f"Ism: {user.full_name}\n\n"
        f"Bu ID ni admin ga yuboring.",
        parse_mode="Markdown"
    )


# ============================================================
# Chek surati qabul qilish
# ============================================================
async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ALLOWED_USERS:
        await update.message.reply_text(f"❌ Ruxsat yo'q. Sizning ID: {user_id}")
        return

    user_info = ALLOWED_USERS[user_id]
    msg = await update.message.reply_text("📸 Chekni qabul qildim, AI bilan o'qiyapman...")

    photo = update.message.photo[-1]
    file = await context.bot.get_file(photo.file_id)
    photo_bytes = bytes(await file.download_as_bytearray())

    try:
        result = analyze_receipt_with_gemini(photo_bytes)
    except Exception as e:
        log.error(f"Gemini xato: {e}")
        await msg.edit_text(
            f"⚠️ AI o'qishda xato:\n`{str(e)[:200]}`\n\n"
            "Qaytadan urinib ko'ring yoki Sheets ga qo'lda yozing.",
            parse_mode="Markdown"
        )
        return

    text = (
        f"✅ *Aniqladim:*\n\n"
        f"🏪 *Joy:* {result.get('vendor', 'noma\\'lum')}\n"
        f"💵 *Summa:* {result.get('amount', 0):,} {result.get('currency', 'UZS')}\n"
        f"📅 *Sana:* {result.get('date', 'bugun')}\n\n"
        f"🤖 *Bot taklifi:*\n"
        f"   Bo'lim: {result.get('suggested_department', 'ADMINISTRATIV')}\n"
        f"   Kategoriya: {result.get('suggested_category', 'Boshqa')}\n\n"
        f"Bo'limni tanlang:"
    )

    keyboard = [[InlineKeyboardButton(d, callback_data=f"d|{d}")] for d in DEPARTMENTS.keys()]

    context.user_data["pending"] = {
        "amount":   result.get("amount", 0),
        "currency": result.get("currency", "UZS"),
        "vendor":   result.get("vendor", ""),
        "date":     result.get("date", ""),
        "ocr_text": result.get("raw_text", "")[:200],
        "photo_id": photo.file_id,
        "user_name": user_info["name"],
        "user_id": user_id,
    }

    await msg.edit_text(text, parse_mode="Markdown",
                        reply_markup=InlineKeyboardMarkup(keyboard))


def analyze_receipt_with_gemini(image_bytes: bytes) -> dict:
    """Gemini 2.5 Flash orqali O'zbekiston cheklarini o'qish."""
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(
        'gemini-2.5-flash',
        generation_config={"response_mime_type": "application/json"}
    )

    prompt = """Bu O'zbekistondan kassa cheki yoki to'lov tasdig'i. JSON formatda javob bering:

{
  "vendor": "savdo nuqtasi nomi",
  "amount": son (faqat raqam, vergulsiz),
  "currency": "UZS" yoki "USD",
  "date": "DD.MM.YYYY yoki bo'sh",
  "raw_text": "chek matnining qisqa qismi",
  "suggested_department": "MARKETING|HR|ADMINISTRATIV|SOTUV|AMORTIZATSIYA|O'QUV|EHSON",
  "suggested_category": "kategoriya"
}

Kategoriyalash logikasi:
- Magazin/restoran/Korzinka/Makro → ADMINISTRATIV → Oziq-ovqat
- Yandex.Taxi/MyTaxi/Bolt → ADMINISTRATIV → Yo'lkira
- HET, Hududiy elektr → ADMINISTRATIV → Kommunal
- Facebook/Instagram/TikTok/Google Ads → MARKETING → Target
- Hamkorbank/NBU/Trustbank → ADMINISTRATIV → Bank
- Mediapark/IDEA/texnika → AMORTIZATSIYA → Texnika
- Bilmasangiz: ADMINISTRATIV → Boshqa"""

    response = model.generate_content([
        {"mime_type": "image/jpeg", "data": image_bytes},
        prompt
    ])

    text = response.text.strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end+1]

    return json.loads(text)


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.split("|")
    action = parts[0]

    if action == "d":
        dept = parts[1]
        context.user_data["pending"]["department"] = dept
        cats = DEPARTMENTS.get(dept, ["Boshqa"])
        kb = [[InlineKeyboardButton(c, callback_data=f"c|{c}")] for c in cats]
        await query.edit_message_text(
            f"✓ Bo'lim: *{dept}*\n\nKategoriyani tanlang:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif action == "c":
        cat = parts[1]
        context.user_data["pending"]["category"] = cat
        kb = [[InlineKeyboardButton(p, callback_data=f"p|{p}")] for p in PROJECTS]
        await query.edit_message_text(
            f"✓ Kategoriya: *{cat}*\n\nQaysi loyihaga?",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif action == "p":
        proj = parts[1]
        data = context.user_data["pending"]
        data["project"] = proj

        result = send_to_sheets(data)
        if result.get("ok"):
            await query.edit_message_text(
                f"✅ *Sheets ga yozildi!*\n\n"
                f"🏪 {data['vendor']}\n"
                f"💵 {data['amount']:,} {data['currency']}\n"
                f"📂 {data['department']} → {data['category']}\n"
                f"🎯 Loyiha: {proj}\n\n"
                f"📋 Inbox qator: #{result.get('row', '?')}\n\n"
                f"Moliyachi tasdig'ini kuting.",
                parse_mode="Markdown"
            )
        else:
            await query.edit_message_text(
                f"❌ Yozishda xato:\n`{result.get('error', 'nomalum')}`",
                parse_mode="Markdown"
            )


def send_to_sheets(data: dict) -> dict:
    payload = {
        "type": "expense",
        "telegram_user":    f"@{data.get('user_name', 'user')}",
        "telegram_user_id": data.get("user_id", 0),
        "photo_url":        f"telegram://photo/{data.get('photo_id', '')}",
        "ocr_text":         data.get("ocr_text", ""),
        "detected_amount":  data.get("amount", 0),
        "detected_currency": data.get("currency", "UZS"),
        "suggested_category":   data.get("category", ""),
        "suggested_department": data.get("department", ""),
        "project":              data.get("project", "Umumiy"),
    }
    try:
        r = requests.post(SHEETS_WEBHOOK_URL, json=payload, timeout=20)
        return r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ============================================================
def main():
    if not TELEGRAM_BOT_TOKEN:
        print("❌ TELEGRAM_BOT_TOKEN yo'q!")
        return
    if not GEMINI_API_KEY:
        print("❌ GEMINI_API_KEY yo'q!")
        return
    if not SHEETS_WEBHOOK_URL:
        print("❌ SHEETS_WEBHOOK_URL yo'q!")
        return

    # Flask thread (Render keep-alive)
    Thread(target=run_flask, daemon=True).start()
    log.info(f"🌐 Flask web server: port {PORT}")

    # Telegram bot
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(CallbackQueryHandler(button_callback))

    log.info("🤖 iMed bot ishga tushdi (Gemini bilan)")
    app.run_polling()


if __name__ == "__main__":
    main()
