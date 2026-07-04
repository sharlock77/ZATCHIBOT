"""
ZATCHIBOT - بوت تيليغرام ذكي للرد على المتابعين والعملاء
=========================================================
يعتمد على:
  - python-telegram-bot (للتواصل مع تيليغرام)
  - Anthropic Claude API (للردود الذكية)

طريقة التشغيل:
  1. pip install -r requirements.txt
  2. انسخ .env.example إلى .env واملأ القيم
  3. عدّل ملف store_info.txt بمعلومات متجرك/خدمتك
  4. python bot.py
"""

import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update, InputMediaPhoto
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from anthropic import Anthropic

# -------------------------------------------------------------------
# الإعدادات الأساسية
# -------------------------------------------------------------------
load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()
}

BASE_DIR = Path(__file__).parent
STORE_INFO_FILE = BASE_DIR / "store_info.txt"
USERS_DB_FILE = BASE_DIR / "users.json"
HISTORY_LIMIT = 8  # عدد الرسائل الأخيرة التي يتذكرها البوت لكل مستخدم

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("ZATCHIBOT")

claude_client = Anthropic(api_key=ANTHROPIC_API_KEY)

# ذاكرة محادثة بسيطة داخل الذاكرة (لكل مستخدم قائمة رسائل)
conversation_memory: dict[int, list[dict]] = {}


# -------------------------------------------------------------------
# أدوات مساعدة: تخزين المستخدمين
# -------------------------------------------------------------------
def load_users() -> dict:
    if USERS_DB_FILE.exists():
        try:
            return json.loads(USERS_DB_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_user(user_id: int, name: str, username: str | None) -> None:
    users = load_users()
    users[str(user_id)] = {"name": name, "username": username or ""}
    USERS_DB_FILE.write_text(
        json.dumps(users, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def get_store_system_prompt() -> str:
    if STORE_INFO_FILE.exists():
        return STORE_INFO_FILE.read_text(encoding="utf-8")
    return "أنت مساعد ذكي ودود اسمه ZATCHIBOT، رد على العملاء بأدب واختصار."


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


# -------------------------------------------------------------------
# استدعاء Claude للحصول على رد ذكي
# -------------------------------------------------------------------
def ask_claude(user_id: int, user_message: str) -> str:
    history = conversation_memory.get(user_id, [])
    history.append({"role": "user", "content": user_message})
    history = history[-HISTORY_LIMIT:]

    try:
        response = claude_client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=600,
            system=get_store_system_prompt(),
            messages=history,
        )
        reply_text = "".join(
            block.text for block in response.content if block.type == "text"
        ).strip()
        if not reply_text:
            reply_text = "عذراً، لم أستطع تكوين رد الآن. حاول مرة أخرى."
    except Exception as exc:  # noqa: BLE001
        logger.exception("خطأ أثناء الاتصال بـ Claude")
        reply_text = "حدث خطأ تقني مؤقت أثناء معالجة سؤالك، حاول بعد قليل 🙏"

    history.append({"role": "assistant", "content": reply_text})
    conversation_memory[user_id] = history[-HISTORY_LIMIT:]
    return reply_text


# -------------------------------------------------------------------
# أوامر عامة (لأي مستخدم/متابع)
# -------------------------------------------------------------------
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    save_user(user.id, user.full_name, user.username)
    await update.message.reply_text(
        f"أهلاً بك {user.first_name}! 👋\n"
        "أنا *ZATCHIBOT*، مساعدك الذكي.\n"
        "اسألني أي سؤال عن منتجاتنا أو خدماتنا وسأجاوبك فوراً.\n\n"
        "أوامر مفيدة:\n"
        "/help - عرض المساعدة\n"
        "/human - طلب التحدث مع فريق الدعم البشري\n"
        "/reset - مسح ذاكرة المحادثة والبدء من جديد",
        parse_mode="Markdown",
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    base_help = (
        "📖 *الأوامر المتاحة:*\n"
        "/start - بدء استخدام البوت\n"
        "/help - عرض هذه القائمة\n"
        "/human - تنبيه فريق الدعم البشري بطلبك\n"
        "/reset - مسح ذاكرة محادثتك الحالية\n\n"
        "أو ببساطة اكتب سؤالك مباشرة وسأرد عليك بالذكاء الاصطناعي 🤖"
    )
    if is_admin(user_id):
        base_help += (
            "\n\n🔑 *أوامر الأدمن:*\n"
            "/broadcast <رسالة> - إرسال رسالة نصية لكل من راسل البوت\n"
            "/reply <user_id> <رسالة> - الرد يدوياً على مستخدم معيّن\n"
            "/sendphoto <user_id> - أرسل صورة (كرد/تعليق) لهذا الأمر لإرسالها لمستخدم معيّن\n"
            "/broadcastphoto - أرسل صورة (كرد/تعليق) لهذا الأمر لبثّها للجميع\n"
            "/users - عرض عدد المستخدمين المسجّلين"
        )
    await update.message.reply_text(base_help, parse_mode="Markdown")


async def reset_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conversation_memory.pop(update.effective_user.id, None)
    await update.message.reply_text("تم مسح ذاكرة المحادثة ✅ يمكنك البدء من جديد.")


async def human_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await update.message.reply_text(
        "تم إرسال طلبك، سيتواصل معك أحد أفراد فريقنا قريباً 🙏"
    )
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=admin_id,
                text=(
                    f"🔔 طلب تواصل بشري من: {user.full_name} "
                    f"(@{user.username or 'بدون يوزر'} | ID: {user.id})\n"
                    f"للرد عليه استخدم: /reply {user.id} رسالتك"
                ),
            )
        except Exception:  # noqa: BLE001
            logger.exception("تعذر إشعار الأدمن %s", admin_id)


# -------------------------------------------------------------------
# استقبال أي رسالة نصية عادية -> الرد عبر Claude
# -------------------------------------------------------------------
async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    save_user(user.id, user.full_name, user.username)

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
    reply = ask_claude(user.id, update.message.text)
    await update.message.reply_text(reply)


# -------------------------------------------------------------------
# أوامر الأدمن (صاحب المتجر/الخدمة)
# -------------------------------------------------------------------
async def admin_only_guard(update: Update) -> bool:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ هذا الأمر مخصص للأدمن فقط.")
        return False
    return True


async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await admin_only_guard(update):
        return
    message_text = " ".join(context.args)
    if not message_text:
        await update.message.reply_text("الاستخدام: /broadcast رسالتك هنا")
        return

    users = load_users()
    sent, failed = 0, 0
    for uid in users:
        try:
            await context.bot.send_message(chat_id=int(uid), text=message_text)
            sent += 1
        except Exception:  # noqa: BLE001
            failed += 1
    await update.message.reply_text(f"✅ تم الإرسال إلى {sent} مستخدم. فشل: {failed}")


async def reply_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await admin_only_guard(update):
        return
    if len(context.args) < 2:
        await update.message.reply_text("الاستخدام: /reply <user_id> رسالتك هنا")
        return
    target_id = context.args[0]
    message_text = " ".join(context.args[1:])
    try:
        await context.bot.send_message(chat_id=int(target_id), text=message_text)
        await update.message.reply_text("✅ تم إرسال الرد.")
    except Exception as exc:  # noqa: BLE001
        await update.message.reply_text(f"⚠️ فشل الإرسال: {exc}")


async def sendphoto_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """يُستخدم كـ رد (reply) على صورة، مع الأمر: /sendphoto <user_id> [تعليق]"""
    if not await admin_only_guard(update):
        return
    if not context.args:
        await update.message.reply_text("الاستخدام: أرسل صورة، وفي التعليق/الرد اكتب: /sendphoto <user_id>")
        return
    if not update.message.reply_to_message or not update.message.reply_to_message.photo:
        await update.message.reply_text("يجب الرد (reply) على رسالة تحتوي صورة باستخدام هذا الأمر.")
        return

    target_id = context.args[0]
    caption = " ".join(context.args[1:]) if len(context.args) > 1 else None
    photo_file_id = update.message.reply_to_message.photo[-1].file_id
    try:
        await context.bot.send_photo(chat_id=int(target_id), photo=photo_file_id, caption=caption)
        await update.message.reply_text("✅ تم إرسال الصورة.")
    except Exception as exc:  # noqa: BLE001
        await update.message.reply_text(f"⚠️ فشل الإرسال: {exc}")


async def broadcastphoto_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """يُستخدم كـ رد (reply) على صورة لبثّها لجميع المستخدمين."""
    if not await admin_only_guard(update):
        return
    if not update.message.reply_to_message or not update.message.reply_to_message.photo:
        await update.message.reply_text("يجب الرد (reply) على رسالة تحتوي صورة باستخدام هذا الأمر.")
        return

    caption = " ".join(context.args) if context.args else None
    photo_file_id = update.message.reply_to_message.photo[-1].file_id
    users = load_users()
    sent, failed = 0, 0
    for uid in users:
        try:
            await context.bot.send_photo(chat_id=int(uid), photo=photo_file_id, caption=caption)
            sent += 1
        except Exception:  # noqa: BLE001
            failed += 1
    await update.message.reply_text(f"✅ تم بث الصورة إلى {sent} مستخدم. فشل: {failed}")


async def users_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await admin_only_guard(update):
        return
    users = load_users()
    await update.message.reply_text(f"👥 عدد المستخدمين المسجّلين: {len(users)}")


# -------------------------------------------------------------------
# نقطة تشغيل البوت
# -------------------------------------------------------------------
def build_application() -> Application:
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("يرجى ضبط TELEGRAM_BOT_TOKEN في ملف .env")
    if not ANTHROPIC_API_KEY:
        raise RuntimeError("يرجى ضبط ANTHROPIC_API_KEY في ملف .env")

    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    # أوامر عامة
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("reset", reset_command))
    app.add_handler(CommandHandler("human", human_command))

    # أوامر الأدمن
    app.add_handler(CommandHandler("broadcast", broadcast_command))
    app.add_handler(CommandHandler("reply", reply_command))
    app.add_handler(CommandHandler("sendphoto", sendphoto_command))
    app.add_handler(CommandHandler("broadcastphoto", broadcastphoto_command))
    app.add_handler(CommandHandler("users", users_command))

    # أي رسالة نصية عادية (وليست أمراً) -> رد ذكي عبر Claude
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))

    return app


def main() -> None:
    app = build_application()
    logger.info("🚀 ZATCHIBOT يعمل الآن... اضغط Ctrl+C للإيقاف")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
