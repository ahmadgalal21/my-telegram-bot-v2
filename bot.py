import logging
import json
import asyncio
import os
import fitz
import google.generativeai as genai
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

GEMINI_API_KEY = "AIzaSyBjZLCI0_HTgawk2R-MynaC9Xj05DohHeo"
TELEGRAM_TOKEN = "8299787837:AAG917qPf7XlGTFOPjD4kirFlHNPhg1C63c"

genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel('gemini-2.5-flash')

MODE_CHAT = "💬 AI Chat"
MODE_QUIZ = "📝 Generate 20 MCQs"
MODE_SPLIT = "✂️ Split PDF"

async def start(update, context):
    context.user_data['mode'] = MODE_CHAT
    keyboard = [[KeyboardButton(MODE_CHAT), KeyboardButton(MODE_QUIZ)], [KeyboardButton(MODE_SPLIT)]]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    name = update.effective_user.first_name or "User"
    text = (f"Welcome {name} .! 🤖\n\nChoose a mode:\n1. <b>{MODE_CHAT}</b>: Talk to AI.\n2. <b>{MODE_QUIZ}</b>: Text/PDF to 20 MCQs.\n3. <b>{MODE_SPLIT}</b>: Extract pages from PDF.")
    await update.message.reply_text(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)

async def handle_message(update, context):
    text = update.message.text
    if not text: return
    if text in [MODE_CHAT, MODE_QUIZ, MODE_SPLIT]:
        context.user_data['mode'] = text
        if 'pending_pdf' in context.user_data:
            if os.path.exists(context.user_data['pending_pdf']):
                os.remove(context.user_data['pending_pdf'])
            context.user_data.pop('pending_pdf', None)
        await update.message.reply_text(f"Switched to <b>{text}</b>", parse_mode=ParseMode.HTML)
        return
    mode = context.user_data.get('mode', MODE_CHAT)
    if mode == MODE_SPLIT and 'pending_pdf' in context.user_data:
        await split_pdf_logic(update, context, text)
        return
    if mode == MODE_QUIZ:
        await generate_quiz(update, text)
    else:
        try:
            res = await asyncio.to_thread(model.generate_content, text)
            await update.message.reply_text(res.text)
        except Exception as e:
            logger.error(f"Chat error: {e}")
            await update.message.reply_text("AI Error")

async def generate_quiz(update, text):
    msg = await update.message.reply_text("Generating 20 MCQs... ⏳")
    prompt = (f"Create 20 MCQs in ENGLISH from: '{text[:8000]}'. Return ONLY JSON: {{'quizzes': [{{'question': str, 'options': [str, str, str, str], 'correct_option_index': int}}]}}")
    try:
        res = await asyncio.to_thread(model.generate_content, prompt, generation_config=genai.types.GenerationConfig(response_mime_type="application/json"))
        data = json.loads(res.text)
        quizzes = data.get('quizzes', [])
        await msg.edit_text(f"Sending {len(quizzes)} questions...")
        for q in quizzes:
            await update.message.reply_poll(question=q['question'], options=q['options'], correct_option_id=q['correct_option_index'], type='quiz', is_anonymous=False)
            await asyncio.sleep(0.1)
    except Exception as e:
        logger.error(f"Quiz error: {e}")
        await msg.edit_text("Error generating quiz")

async def handle_doc(update, context):
    doc = update.message.document
    if not doc or not (doc.mime_type == 'application/pdf' or doc.file_name.lower().endswith('.pdf')):
        await update.message.reply_text("Please send a valid PDF file. 📄")
        return
    status_msg = await update.message.reply_text("Processing your PDF... 📥")
    try:
        file = await context.bot.get_file(doc.file_id)
        path = f"file_{doc.file_id}.pdf"
        await file.download_to_drive(path)
        mode = context.user_data.get('mode', MODE_CHAT)
        if mode == MODE_SPLIT:
            context.user_data['pending_pdf'] = path
            context.user_data['pending_name'] = doc.file_name
            await status_msg.edit_text("PDF received! Now, send the page range (e.g., <b>1-5</b>). ✂️", parse_mode=ParseMode.HTML)
        else:
            context.user_data['mode'] = MODE_QUIZ
            await status_msg.edit_text("PDF detected! Reading content... 📄🔍")
            text = ""
            with fitz.open(path) as pdf:
                for page in pdf: text += page.get_text()
            os.remove(path)
            await generate_quiz(update, text)
    except Exception as e:
        logger.error(f"File handling error: {e}")
        await status_msg.edit_text("Failed to process the file. Please try again.")

async def split_pdf_logic(update, context, range_text):
    path = context.user_data.get('pending_pdf')
    if not path or not os.path.exists(path):
        await update.message.reply_text("Please send the PDF file first.")
        return
    try:
        range_text = range_text.replace(" ", "")
        start_p, end_p = map(int, range_text.split('-'))
        status_msg = await update.message.reply_text(f"Extracting pages {start_p}-{end_p}... ✂️")
        out_name = f"Extracted_{start_p}-{end_p}_{context.user_data.get('pending_name', 'document.pdf')}"
        out_path = f"out_{start_p}_{end_p}.pdf"
        with fitz.open(path) as src:
            if start_p < 1 or end_p > len(src) or start_p > end_p:
                await status_msg.edit_text(f"Invalid range! PDF has {len(src)} pages.")
                return
            dest = fitz.open()
            dest.insert_pdf(src, from_page=start_p-1, to_page=end_p-1)
            dest.save(out_path)
            dest.close()
        with open(out_path, 'rb') as f:
            await update.message.reply_document(f, filename=out_name)
        os.remove(out_path)
        os.remove(path)
        context.user_data.pop('pending_pdf', None)
        await status_msg.delete()
    except Exception as e:
        logger.error(f"Split error: {e}")
        await update.message.reply_text("Invalid format! Use: 1-5")

def main():
    application = Application.builder().token(TELEGRAM_TOKEN).connect_timeout(60).read_timeout(60).write_timeout(60).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_doc))
    application.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
