import os
import sqlite3
import logging
from telebot import TeleBot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from groq import Groq

# Secrets must be added in FadeHost Environment, never in this file.
BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY_2") or os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
DB_PATH = os.getenv("DB_PATH", "danabot_edu.sqlite3")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger("danabot_edu")

if not BOT_TOKEN:
    raise RuntimeError("Missing BOT_TOKEN environment variable")
if not GROQ_API_KEY:
    raise RuntimeError(
        "Missing Groq API key. Set GROQ_API_KEY_2 in FadeHost Environment."
    )

bot = TeleBot(BOT_TOKEN)
groq_client = Groq(api_key=GROQ_API_KEY, timeout=45.0, max_retries=1)
sessions = {}


def connect_db():
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            language TEXT,
            role TEXT,
            grade TEXT,
            school TEXT,
            subject TEXT,
            teaching_grades TEXT,
            teacher_subject TEXT,
            display_name TEXT,
            interests TEXT
        )
    """)
    con.commit()
    return con


def save_user(user_id, **values):
    allowed = {
        "language", "role", "grade", "school", "subject",
        "teaching_grades", "teacher_subject", "display_name", "interests"
    }
    values = {k: v for k, v in values.items() if k in allowed}
    if not values:
        return
    con = connect_db()
    con.execute("INSERT OR IGNORE INTO users(user_id) VALUES(?)", (user_id,))
    for key, value in values.items():
        con.execute(f"UPDATE users SET {key}=? WHERE user_id=?", (value, user_id))
    con.commit()
    con.close()


def get_user(user_id):
    con = connect_db()
    row = con.execute("""
        SELECT language, role, grade, school, subject, teaching_grades,
               teacher_subject, display_name, interests
        FROM users WHERE user_id=?
    """, (user_id,)).fetchone()
    con.close()
    keys = [
        "language", "role", "grade", "school", "subject",
        "teaching_grades", "teacher_subject", "display_name", "interests"
    ]
    return dict(zip(keys, row)) if row else {}


def keyboard(rows):
    markup = InlineKeyboardMarkup()
    for row in rows:
        markup.row(*[
            InlineKeyboardButton(label, callback_data=data)
            for label, data in row
        ])
    return markup


def put_screen(chat_id, text, reply_markup=None, message_id=None):
    if message_id:
        try:
            return bot.edit_message_text(
                text, chat_id, message_id, reply_markup=reply_markup
            )
        except Exception:
            logger.debug("Could not edit the previous bot message; sending a new one.")
    return bot.send_message(chat_id, text, reply_markup=reply_markup)


def screen_id(user_id, message_id):
    sessions.setdefault(user_id, {})
    sessions[user_id]["message_id"] = message_id


def set_step(user_id, step, **values):
    sessions.setdefault(user_id, {})
    sessions[user_id]["step"] = step
    sessions[user_id].update(values)


def language_of(user_id):
    return (
        sessions.get(user_id, {}).get("language")
        or get_user(user_id).get("language")
        or "fa"
    )


def is_fa(user_id):
    return language_of(user_id) == "fa"


def show_connecting(chat_id, message_id, fa=True):
    return put_screen(
        chat_id,
        "⏳ در حال اتصال..." if fa else "⏳ Connecting...",
        message_id=message_id
    )


def subject_keyboard(fa):
    if fa:
        return keyboard([
            [("ریاضی", "subject_math"), ("علوم", "subject_science")],
            [("فارسی", "subject_persian"), ("زبان انگلیسی", "subject_english")],
            [("مطالعات اجتماعی", "subject_social"), ("سایر درس‌ها", "subject_other")]
        ])
    return keyboard([
        [("Mathematics", "subject_math"), ("Science", "subject_science")],
        [("Persian", "subject_persian"), ("English", "subject_english")],
        [("Social studies", "subject_social"), ("Other", "subject_other")]
    ])


@bot.message_handler(commands=["start"])
def start(message):
    user_id = message.from_user.id
    sessions[user_id] = {"step": "language"}
    sent = bot.send_message(
        message.chat.id,
        "به <b>DANABOT EDU</b> خوش آمدید!\nزبان خود را انتخاب کنید:",
        reply_markup=keyboard([[("فارسی", "lang_fa"), ("English", "lang_en")]]),
        parse_mode="HTML"
    )
    screen_id(user_id, sent.message_id)


@bot.message_handler(commands=["reset"])
def reset(message):
    start(message)


@bot.message_handler(commands=["help"])
def help_command(message):
    fa = language_of(message.from_user.id) == "fa"
    bot.send_message(
        message.chat.id,
        "برای شروع دوباره /start و برای بازنشانی مراحل /reset را بزنید."
        if fa else "Send /start to begin or /reset to restart the setup."
    )


@bot.callback_query_handler(func=lambda call: True)
def callbacks(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    message_id = call.message.message_id
    data = call.data
    bot.answer_callback_query(call.id)
    screen_id(user_id, message_id)

    if data in ("lang_fa", "lang_en"):
        language = "fa" if data == "lang_fa" else "en"
        sessions.setdefault(user_id, {})
        sessions[user_id]["language"] = language
        save_user(user_id, language=language)
        show_connecting(chat_id, message_id, language == "fa")
        set_step(user_id, "role", language=language)
        rows = (
            [[("دانش‌آموز هستم 🎓", "role_student"), ("معلم هستم 👨‍🏫", "role_teacher")]]
            if language == "fa"
            else [[("I am a student 🎓", "role_student"), ("I am a teacher 👨‍🏫", "role_teacher")]]
        )
        put_screen(
            chat_id,
            "نقش خود را انتخاب کنید:" if language == "fa" else "Choose your role:",
            keyboard(rows), message_id
        )
        return

    fa = is_fa(user_id)

    if data in ("role_student", "role_teacher"):
        role = "student" if data == "role_student" else "teacher"
        save_user(user_id, role=role)
        show_connecting(chat_id, message_id, fa)
        if role == "student":
            set_step(user_id, "student_grade", role=role)
            rows = [
                [(f"پایه {g}" if fa else f"Grade {g}", f"grade_{g}") for g in ("7", "8", "9")],
                [(f"پایه {g}" if fa else f"Grade {g}", f"grade_{g}") for g in ("10", "11", "12")]
            ]
            put_screen(
                chat_id,
                "پایه تحصیلی خود را انتخاب کنید:" if fa else "Choose your school grade:",
                keyboard(rows), message_id
            )
        else:
            set_step(user_id, "teacher_grades", role=role)
            put_screen(
                chat_id,
                "پایه‌هایی را که تدریس می‌کنید بنویسید (مثلاً هفتم و هشتم):"
                if fa else "Type the grades you teach (for example, grades 7 and 8):",
                message_id=message_id
            )
        return

    if data.startswith("grade_"):
        grade = data.split("_", 1)[1]
        save_user(user_id, grade=grade)
        set_step(user_id, "school", grade=grade)
        show_connecting(chat_id, message_id, fa)
        put_screen(
            chat_id,
            "نام مدرسه‌ای که در آن درس می‌خوانید را بنویسید:"
            if fa else "Type the name of your school:",
            message_id=message_id
        )
        return

    subject_map = {
        "subject_math": ("ریاضی", "Mathematics"),
        "subject_science": ("علوم", "Science"),
        "subject_persian": ("فارسی", "Persian"),
        "subject_english": ("زبان انگلیسی", "English"),
        "subject_social": ("مطالعات اجتماعی", "Social studies"),
        "subject_other": ("سایر درس‌ها", "Other")
    }
    if data in subject_map:
        subject = subject_map[data][0 if fa else 1]
        save_user(user_id, subject=subject)
        set_step(user_id, "question", subject=subject)
        put_screen(
            chat_id,
            f"سؤال خود را دربارهٔ {subject} بنویسید."
            if fa else f"Write your question about {subject}.",
            message_id=message_id
        )


@bot.message_handler(content_types=["text"])
def handle_text(message):
    user_id = message.from_user.id
    question = (message.text or "").strip()
    if not question or question.startswith("/"):
        return

    session = sessions.get(user_id)
    profile = get_user(user_id)
    if not session:
        bot.send_message(
            message.chat.id,
            "برای شروع /start را بزنید."
            if profile.get("language", "fa") == "fa"
            else "Send /start to begin."
        )
        return

    step = session.get("step")
    fa = is_fa(user_id)
    message_id = session.get("message_id")

    if step == "school":
        save_user(
            user_id,
            school=question,
            display_name=message.from_user.first_name or ""
        )
        set_step(user_id, "student_subject")
        put_screen(
            message.chat.id,
            "مدرسه ثبت شد. حالا درس موردنظرت را انتخاب کن:"
            if fa else "School saved. Now choose a subject:",
            subject_keyboard(fa), message_id
        )
        return

    if step == "teacher_grades":
        save_user(user_id, teaching_grades=question)
        set_step(user_id, "teacher_subject")
        put_screen(
            message.chat.id,
            "چه درسی تدریس می‌کنید؟ نام درس را بنویسید:"
            if fa else "Which subject do you teach? Type its name:",
            message_id=message_id
        )
        return

    if step == "teacher_subject":
        save_user(
            user_id,
            teacher_subject=question,
            display_name=message.from_user.first_name or ""
        )
        set_step(user_id, "teacher_ready")
        put_screen(
            message.chat.id,
            "اطلاعات شما ثبت شد. حالا درخواست یا سؤال آموزشی‌تان را بنویسید."
            if fa else "Your details are saved. Now type your teaching request or question.",
            message_id=message_id
        )
        return

    if step in ("question", "teacher_ready"):
        put_screen(
            message.chat.id,
            "⏳ در حال بررسی سؤال..." if fa else "⏳ Thinking...",
            message_id=message_id
        )
        try:
            profile = get_user(user_id)
            if profile.get("role") == "student":
                role_info = (
                    f"Student, grade {profile.get('grade', 'unknown')}, "
                    f"school {profile.get('school', 'unknown')}"
                )
                subject = profile.get("subject") or "General"
            else:
                role_info = (
                    f"Teacher, teaches grades "
                    f"{profile.get('teaching_grades', 'unknown')}"
                )
                subject = profile.get("teacher_subject") or "General"

            system_prompt = (
                "You are DANABOT EDU, a careful educational assistant. "
                "Answer in the same language as the user. Be clear, concise, "
                "age-appropriate for the stated grade, and explain step by step "
                "when useful. Do not invent facts. If uncertain, say so."
            )
            user_prompt = (
                f"User profile: {role_info}. Subject: {subject}.\n"
                f"User question: {question}"
            )

            result = groq_client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.4,
                max_tokens=900
            )
            answer = result.choices[0].message.content
            if not answer:
                raise RuntimeError("Groq returned an empty answer.")

            put_screen(message.chat.id, answer.strip(), message_id=message_id)
            set_step(
                user_id,
                "question" if profile.get("role") == "student" else "teacher_ready"
            )

        except Exception as exc:
            # This prints the real error and traceback in FadeHost Console.
            logger.exception(
                "AI request failed. Exception type: %s",
                type(exc).__name__
            )
            error_text = (
                "ارتباط با هوش مصنوعی ناموفق بود. لطفاً چند دقیقه بعد دوباره تلاش کن."
                if fa else
                "The AI request failed. Please try again in a few minutes."
            )
            put_screen(message.chat.id, error_text, message_id=message_id)
        return

    put_screen(
        message.chat.id,
        "برای شروع دوباره /start را بزنید."
        if fa else "Send /start to begin.",
        message_id=message_id
    )


if __name__ == "__main__":
    con = connect_db()
    con.close()
    logger.info("DANABOT EDU is starting. Model: %s", GROQ_MODEL)
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
