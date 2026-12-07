import asyncio, csv, io, logging, os, sqlite3, zipfile, shutil, subprocess
from datetime import datetime
from pathlib import Path
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, BufferedInputFile, FSInputFile, BotCommand
from dotenv import load_dotenv

load_dotenv()
TOKEN=os.getenv("BOT_TOKEN","")
ADMIN_ID=int(os.getenv("ADMIN_ID","0"))
DB=Path(os.getenv("DB_PATH","data/checker.sqlite3"))
FILES=Path(os.getenv("UPLOAD_DIR","uploads"))
DB.parent.mkdir(parents=True,exist_ok=True); FILES.mkdir(parents=True,exist_ok=True)
logging.basicConfig(level=logging.INFO)
log=logging.getLogger("matsuo-checker")

class Flow(StatesGroup):
    like_roster=State(); like_author=State(); like_photos=State()
    sub_roster=State(); sub_person=State(); sub_photos=State()
    review=State()

def connect():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def init_db():
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS checks(id INTEGER PRIMARY KEY,kind TEXT,label TEXT,status TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS days(id INTEGER PRIMARY KEY,check_id INTEGER,name TEXT,date TEXT,status TEXT);
        CREATE TABLE IF NOT EXISTS members(id INTEGER PRIMARY KEY,check_id INTEGER,nick TEXT,rest INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY,day_id INTEGER,author TEXT,status TEXT);
        CREATE TABLE IF NOT EXISTS screenshots(id INTEGER PRIMARY KEY, parent_type TEXT,parent_id INTEGER,file_id TEXT,path TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS post_results(id INTEGER PRIMARY KEY,post_id INTEGER,nick TEXT,liked INTEGER DEFAULT 0,commented INTEGER DEFAULT 0,missed INTEGER DEFAULT 0,note TEXT);
        CREATE TABLE IF NOT EXISTS sub_people(id INTEGER PRIMARY KEY,check_id INTEGER,nick TEXT,source_account TEXT,target_account TEXT,target_private TEXT);
        CREATE TABLE IF NOT EXISTS sub_results(id INTEGER PRIMARY KEY,person_id INTEGER,account TEXT,found_following TEXT,found_followers TEXT,mutual TEXT,non_mutual TEXT,note TEXT);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_post_results_post_nick ON post_results(post_id,nick);
        CREATE TABLE IF NOT EXISTS review_log(id INTEGER PRIMARY KEY,post_id INTEGER,nick TEXT,old_liked INTEGER,new_liked INTEGER,admin_id INTEGER,created TEXT);
        """)
    with connect() as c:
        cols={row[1] for row in c.execute("PRAGMA table_info(sub_results)")}
        if "confirmed" not in cols: c.execute("ALTER TABLE sub_results ADD COLUMN confirmed INTEGER NOT NULL DEFAULT 0")
        # Keep one latest result per participant; old versions may have been duplicated by repeated OCR.
        c.execute("DELETE FROM sub_results WHERE id NOT IN (SELECT MAX(id) FROM sub_results GROUP BY person_id)")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sub_results_person ON sub_results(person_id)")
def is_admin(uid): return ADMIN_ID != 0 and uid==ADMIN_ID
def kb(rows): return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=a,callback_data=b)] for a,b in rows])
def home(): return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❤️ Like Chat")],[KeyboardButton(text="🔁 Chat Subscriptions")],[KeyboardButton(text="🗃 Архив")],[KeyboardButton(text="🙈 Скрыть меню")]],resize_keyboard=True,one_time_keyboard=True,is_persistent=False,input_field_placeholder="Выбери раздел Matsuo Checker")
def days_kb(checkid): return kb([(d,"day:"+d) for d in ["Понедельник","Вторник","Среда","Четверг","Пятница","Суббота","Воскресенье"]]+[("🏁 Завершить неделю","finish:"+str(checkid))])
def post_kb(): return kb([("🔎 Проверить загруженный пост","checkpost"),("➕ Добавить следующий пост","nextpost"),("✅ Завершить день","finishday")])
def archive_kb(): return kb([("❤️ Архив Like Chat","arch:like"),("🔁 Архив подписок","arch:subs"),("⬅️ Меню","home")])
async def safe_answer(m,text,**kw):
    try: await m.answer(text,**kw)
    except Exception: log.exception("Telegram send error")

async def main():
    if not TOKEN or not ADMIN_ID: raise RuntimeError("Укажи BOT_TOKEN и ADMIN_ID в .env")
    init_db(); bot=Bot(TOKEN); dp=Dispatcher(storage=MemoryStorage())
    await bot.set_my_commands([
        BotCommand(command="start", description="Запустить бота"),
        BotCommand(command="menu", description="Показать главное меню"),
        BotCommand(command="status", description="Статус системы"),
        BotCommand(command="backup", description="Создать резервную копию"),
        BotCommand(command="id", description="Показать мой Telegram ID"),
    ])

    @dp.message(CommandStart())
    async def start(m, state):
        await state.clear()
        if is_admin(m.from_user.id): await m.answer("Matsuo Checker — админ-панель\nВыбери модуль:",reply_markup=home())
        else: await m.answer("Бот закрытый. Доступ только администратору.")
    @dp.message(Command("id"))
    async def getid(m): await m.answer(f"Твой Telegram ID: {m.from_user.id}")

    @dp.message(Command("menu"))
    async def show_menu(m, state):
        if not is_admin(m.from_user.id):
            return await m.answer("Бот закрытый. Доступ только администратору.")
        await state.clear()
        await m.answer("Главное меню Matsuo Checker:", reply_markup=home())

    # Постоянные кнопки главного меню. Регистрируем до обработчиков FSM,
    # чтобы переход в другой раздел сбрасывал незавершённый сценарий.
    @dp.message(F.text == "❤️ Like Chat")
    async def like_menu(m, state):
        if not is_admin(m.from_user.id):
            return await m.answer("Доступ только администратору.")
        await state.clear()
        await state.set_state(Flow.like_roster)
        await m.answer("❤️ LIKE CHAT — новая недельная проверка\nПришли список участников одним сообщением, по одному на строку. Rest можно указать так: nickname — rest. Список действует только для этой недели.", reply_markup=home())

    @dp.message(F.text == "🔁 Chat Subscriptions")
    async def subs_menu(m, state):
        if not is_admin(m.from_user.id):
            return await m.answer("Доступ только администратору.")
        await state.clear()
        await state.set_state(Flow.sub_roster)
        await m.answer("🔁 CHAT SUBSCRIPTIONS — новая проверка\nПришли участников построчно в формате:\nник | аккаунт-источник | целевой аккаунт\nПример: Lika | @lika_main | @lika_private\nСтатус целевого аккаунта (открытый/закрытый) будем выбирать отдельно во время проверки каждого участника.", reply_markup=home())

    @dp.message(F.text == "🙈 Скрыть меню")
    async def hide_menu(m, state):
        if not is_admin(m.from_user.id): return
        await m.answer("Главное меню скрыто. Вернуть его можно через меню команд Telegram: выбери /menu («Показать главное меню»).",reply_markup=ReplyKeyboardRemove())

    @dp.message(F.text == "🗃 Архив")
    async def archive_menu(m, state):
        if not is_admin(m.from_user.id):
            return await m.answer("Доступ только администратору.")
        await state.clear()
        await m.answer("Выбери архив:", reply_markup=archive_kb())

    @dp.message(Command("backup"))
    async def admin_backup(m):
        if not is_admin(m.from_user.id):
            return await m.answer("Доступ только администратору.")
        archive_path=DB.parent / f"matsuo-backup-{datetime.now():%Y%m%d-%H%M%S}.zip"
        keep_archive=False
        try:
            await m.answer("Создаю резервную копию базы и всех сохранённых скриншотов…")
            from backup import create_backup
            await asyncio.to_thread(create_backup,DB,FILES,archive_path)
            size_mb=archive_path.stat().st_size/(1024*1024)
            if size_mb>49:
                keep_archive=True
                return await m.answer(f"Архив слишком большой для отправки ботом ({size_mb:.1f} МБ). Он оставлен на сервере: {archive_path.name}. Скачай его через панель хостинга.")
            await m.answer_document(FSInputFile(archive_path,filename=archive_path.name),
                caption="Резервная копия Matsuo Checker. Сохрани файл отдельно от сервера — он содержит архив проверок и исходные скриншоты.")
        except Exception as exc:
            log.exception("Admin backup failed")
            await m.answer(f"Не удалось создать резервную копию: {exc}")
        finally:
            if not keep_archive:
                archive_path.unlink(missing_ok=True)

    @dp.message(Command("status"))
    async def admin_status(m):
        if not is_admin(m.from_user.id):
            return await m.answer("Доступ только администратору.")
        try:
            with connect() as c:
                integrity=c.execute("PRAGMA integrity_check").fetchone()[0]
                checks=c.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
                shots=c.execute("SELECT COUNT(*) FROM screenshots").fetchone()[0]
            disk=shutil.disk_usage(DB.parent)
            uploads_disk=shutil.disk_usage(FILES)
            try:
                ocr=subprocess.run(["tesseract","--version"],capture_output=True,text=True,timeout=5)
                ocr_status="доступен" if ocr.returncode==0 else "не найден"
            except (OSError,subprocess.TimeoutExpired):
                ocr_status="не найден"
            db_size=DB.stat().st_size/(1024*1024) if DB.exists() else 0
            text=(f"🩺 Matsuo Checker — статус\nБаза данных: {integrity}\n"
                  f"Архивных проверок: {checks}\nСохранённых скриншотов: {shots}\n"
                  f"Размер SQLite: {db_size:.1f} МБ\nOCR Tesseract: {ocr_status}\n"
                  f"Свободно на диске базы: {disk.free // (1024**3)} ГБ\n"
                  f"Свободно на диске скриншотов: {uploads_disk.free // (1024**3)} ГБ")
            await m.answer(text)
        except Exception as exc:
            log.exception("Status command failed")
            await m.answer(f"Не удалось получить статус: {exc}")

    @dp.callback_query(F.data=="home")
    async def gohome(q, state):
        await state.clear()
        await q.message.answer("Выбери модуль:",reply_markup=home())
        await q.answer()

    # LIKE CHAT: roster belongs to this particular weekly check
    @dp.callback_query(F.data=="like")
    async def like_start(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        await state.clear(); await state.set_state(Flow.like_roster)
        await q.message.answer("❤️ LIKE CHAT — новая недельная проверка\nПришли список участников одним сообщением, по одному на строку. Rest можно указать так: nickname — rest. Список действует только для этой недели.")
        await q.answer()
    @dp.message(Flow.like_roster)
    async def like_roster(m, state):
        if not is_admin(m.from_user.id): return
        from roster import parse_like_roster
        try:
            names=parse_like_roster(m.text or "")
        except ValueError as exc:
            return await m.answer(f"Список не сохранён. Исправь ошибки и отправь его снова:\n{exc}")
        if not names: return await m.answer("Не вижу участников. Отправь никнеймы построчно.")
        label=datetime.now().strftime("Like Chat • %d.%m.%Y %H:%M")
        with connect() as c:
            cid=c.execute("INSERT INTO checks(kind,label,status,created) VALUES('like',?,'active',?)",(label,datetime.now().isoformat())).lastrowid
            c.executemany("INSERT INTO members(check_id,nick,rest) VALUES(?,?,?)",[(cid,n,r) for n,r in names])
        await state.update_data(check_id=cid,day_id=None,post_id=None)
        await state.set_state(Flow.like_author)
        await m.answer(f"Список сохранён: {len(names)} участников, Rest: {sum(r for n,r in names)}.\nНачинаем неделю. Выбери первый день:",reply_markup=days_kb(cid))
    @dp.callback_query(F.data.startswith("day:"))
    async def choose_day(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data()
        if not d.get("check_id"): return await q.answer("Сначала создай недельную проверку Like Chat",show_alert=True)
        name=q.data[4:]
        with connect() as c:
            existing=c.execute("SELECT id,status FROM days WHERE check_id=? AND name=? ORDER BY id DESC LIMIT 1",(d["check_id"],name)).fetchone()
            if existing:
                did=existing["id"]
                day_note="Этот день уже был создан — продолжаем добавлять посты в него."
                if existing["status"]=="finished":
                    c.execute("UPDATE days SET status='active' WHERE id=?",(did,))
            else:
                did=c.execute("INSERT INTO days(check_id,name,date,status) VALUES(?,?,?,'active')",(d["check_id"],name,datetime.now().date().isoformat())).lastrowid
                day_note="День создан."
        await state.update_data(day_id=did,post_id=None)
        await state.set_state(Flow.like_author)
        await q.message.answer(f"📅 {name}\n{day_note}\nНапиши автора первого видео / поста (username или имя).")
        await q.answer()
    @dp.message(Flow.like_author)
    async def like_author(m, state):
        if not is_admin(m.from_user.id): return
        d=await state.get_data()
        if not d.get("day_id"): return await m.answer("Выбери день недели кнопкой.")
        author=(m.text or "").strip().lstrip("@")
        if not author: return await m.answer("Напиши автора текстом.")
        with connect() as c: pid=c.execute("INSERT INTO posts(day_id,author,status) VALUES(?,?,'uploading')",(d["day_id"],author)).lastrowid
        await state.update_data(post_id=pid,shot_count=0); await state.set_state(Flow.like_photos)
        await m.answer(f"Автор @{author} сохранён. Теперь присылай скриншоты фото или документами. Можно отправлять много сообщений и альбомов. Когда закончишь, нажми «Проверить пост».",reply_markup=post_kb())
    async def save_file(m,state,parent_type,parent_id):
        f=None
        if m.photo: f=m.photo[-1]
        elif m.document and (m.document.mime_type or "").startswith("image/"): f=m.document
        if not f: return False
        d=await state.get_data()
        ext=".jpg" if m.photo else Path(m.document.file_name or "image.png").suffix or ".png"
        path=FILES/f"{parent_type}_{parent_id}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
        try: await bot.download(f,destination=path)
        except Exception:
            log.exception("Image download failed")
            await m.answer("Не получилось скачать файл с Telegram. Попробуй отправить изображение ещё раз."); return True
        with connect() as c: c.execute("INSERT INTO screenshots(parent_type,parent_id,file_id,path,created) VALUES(?,?,?,?,?)",(parent_type,parent_id,f.file_id,str(path),datetime.now().isoformat()))
        await state.update_data(shot_count=d.get("shot_count",0)+1)
        await m.answer(f"Скриншот сохранён. Загружено: {d.get('shot_count',0)+1}")
        return True
    @dp.message(Flow.like_photos)
    async def like_upload(m, state):
        if not is_admin(m.from_user.id): return
        d=await state.get_data()
        if not d.get("post_id"): return await m.answer("Сначала укажи автора поста.")
        if await save_file(m,state,"post",d["post_id"]): return
        await m.answer("Пришли изображение скриншота или нажми кнопку, если загрузка закончена.",reply_markup=post_kb())
    @dp.callback_query(F.data=="checkpost")
    async def checkpost(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data()
        if not d.get("post_id"): return await q.answer("Нет активного поста",show_alert=True)
        with connect() as c:
            shots=c.execute("SELECT path FROM screenshots WHERE parent_type='post' AND parent_id=? ORDER BY id",(d["post_id"],)).fetchall()
            post=c.execute("SELECT day_id,status FROM posts WHERE id=?",(d["post_id"],)).fetchone()
            if not post: return await q.answer("Пост не найден в базе",show_alert=True)
            roster=c.execute("SELECT nick,rest FROM members WHERE check_id=(SELECT check_id FROM days WHERE id=?)",(post["day_id"],)).fetchall()
        if not shots:
            await q.answer("Нет скриншотов для проверки",show_alert=True); return
        try:
            from ocr import read_image_text, match_roster
            roster_names=[r["nick"] for r in roster if not r["rest"]]
            texts=[]
            for shot in shots:
                texts.append(await asyncio.to_thread(read_image_text,shot["path"]))
            recognized="\n".join(texts)
            matched, uncertain=match_roster(recognized,roster_names)
        except Exception as exc:
            log.exception("OCR failed")
            await q.message.answer(f"Не удалось выполнить OCR: {exc}. Скриншоты сохранены; проверь установку OCR на хостинге.")
            await q.answer(); return
        with connect() as c:
            # Replace prior OCR marks only after the new OCR pass succeeded.
            c.execute("DELETE FROM post_results WHERE post_id=?",(d["post_id"],))
            for r in roster:
                liked=int(r["nick"] in matched) if not r["rest"] else 0
                missed=int(not liked and not r["rest"])
                note=("Rest — не учитывается" if r["rest"] else
                      ("OCR-предположение: "+uncertain[r["nick"]] if r["nick"] in uncertain else
                       ("Найдено в OCR" if liked else "Не найдено в OCR; требуется ручная проверка")))
                c.execute("INSERT INTO post_results(post_id,nick,liked,commented,missed,note) VALUES(?,?,?,0,?,?)",
                          (d["post_id"],r["nick"],liked,missed,note))
            c.execute("UPDATE posts SET status='ocr_done' WHERE id=?",(d["post_id"],))
        lines=[f"Распознано скриншотов: {len(shots)}",f"Совпадений по списку: {len(matched)}"]
        lines.append("❤️ Найдены: "+(", ".join(sorted(matched)) if matched else "никого"))
        absent=[r["nick"] for r in roster if not r["rest"] and r["nick"] not in matched and r["nick"] not in uncertain]
        if absent: lines.append("⚠️ Не найдены (проверь вручную): "+", ".join(absent[:60]))
        if uncertain: lines.append("🟡 Возможные OCR-ошибки: "+", ".join(f"{n}≈{v}" for n,v in list(uncertain.items())[:30]))
        lines.append("Важно: OCR может ошибаться. Результат сохранён как предварительный, исходные скриншоты доступны в архиве.")
        await q.message.answer("\n".join(lines),reply_markup=kb([("📝 Проверить/исправить отметки","review:"+str(d["post_id"])),("🔐 Подтвердить пост","confirmpost:"+str(d["post_id"])),("➕ Следующий пост","nextpost"),("✅ Завершить день","finishday")]))
        await q.answer()

    def review_keyboard(post_id, roster):
        buttons=[]
        for r in roster:
            mark="Rest" if r["rest"] else ("❤️" if r["liked"] else "❌")
            buttons.append((f"{mark} {r['nick']} — переключить","toggle:"+str(post_id)+":"+str(r["id"])))
        buttons.append(("✅ Закончить ручную проверку","reviewdone:"+str(post_id)))
        return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=a,callback_data=b)] for a,b in buttons])

    @dp.callback_query(F.data.startswith("review:"))
    async def review_post(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        pid=int(q.data.split(":")[1])
        with connect() as c:
            post=c.execute("SELECT p.id,d.check_id FROM posts p JOIN days d ON d.id=p.day_id WHERE p.id=?",(pid,)).fetchone()
            if not post: return await q.answer("Пост не найден",show_alert=True)
            rows=c.execute("""SELECT r.id,r.nick,m.rest,r.liked FROM post_results r
                JOIN posts p ON p.id=r.post_id JOIN days d ON d.id=p.day_id
                JOIN members m ON m.check_id=d.check_id AND m.nick=r.nick
                WHERE r.post_id=? AND d.check_id=? ORDER BY r.nick""",(pid,post["check_id"])).fetchall()
        if not rows: return await q.answer("Сначала нажми «Проверить пост» для OCR",show_alert=True)
        await q.message.answer("Ручная проверка: нажми на участника, чтобы переключить отметку лайка. Rest нельзя менять.",reply_markup=review_keyboard(pid,rows))
        await q.answer()

    @dp.callback_query(F.data.startswith("toggle:"))
    async def review_toggle(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        _,pid,rid=q.data.split(":"); pid=int(pid); rid=int(rid)
        with connect() as c:
            row=c.execute("""SELECT r.id,r.post_id,r.nick,r.liked,m.rest FROM post_results r JOIN members m ON m.nick=r.nick
                JOIN posts p ON p.id=r.post_id JOIN days d ON d.id=p.day_id AND d.check_id=m.check_id
                WHERE r.id=? AND r.post_id=?""",(rid,pid)).fetchone()
            if not row: return await q.answer("Отметка не найдена",show_alert=True)
            if row["rest"]: return await q.answer("Rest не участвует в подсчёте",show_alert=True)
            new=0 if row["liked"] else 1
            missed=0 if new else 1
            c.execute("UPDATE post_results SET liked=?,missed=?,note='Подтверждено администратором' WHERE id=?",(new,missed,rid))
            c.execute("INSERT INTO review_log(post_id,nick,old_liked,new_liked,admin_id,created) VALUES(?,?,?,?,?,?)",(pid,row["nick"],row["liked"],new,q.from_user.id,datetime.now().isoformat()))
            rows=c.execute("""SELECT r.id,r.nick,m.rest,r.liked FROM post_results r JOIN members m ON m.nick=r.nick
                JOIN posts p ON p.id=r.post_id JOIN days d ON d.id=p.day_id AND d.check_id=m.check_id
                WHERE r.post_id=? ORDER BY r.nick""",(pid,)).fetchall()
        await q.message.edit_reply_markup(reply_markup=review_keyboard(pid,rows))
        await q.answer(f"{row['nick']}: {'лайк есть' if new else 'лайка нет'}")

    @dp.callback_query(F.data.startswith("reviewdone:"))
    async def review_done(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        pid=int(q.data.split(":")[1])
        with connect() as c:
            post=c.execute("SELECT p.id,d.check_id,p.status FROM posts p JOIN days d ON d.id=p.day_id WHERE p.id=?",(pid,)).fetchone()
            if not post or post["status"] not in ("ocr_done","reviewed","confirmed"):
                return await q.answer("Сначала выполни OCR для этого поста",show_alert=True)
            expected=c.execute("SELECT COUNT(*) FROM members WHERE check_id=?",(post["check_id"],)).fetchone()[0]
            actual=c.execute("SELECT COUNT(*) FROM post_results WHERE post_id=?",(pid,)).fetchone()[0]
            if actual!=expected:
                return await q.answer(f"Отметки неполные: {actual}/{expected}. Запусти OCR заново.",show_alert=True)
            c.execute("UPDATE posts SET status='reviewed' WHERE id=?",(pid,))
        await q.message.answer("Ручная проверка поста завершена. Итоговый отчёт будет учитывать исправленные отметки.")
        await q.answer()

    @dp.callback_query(F.data.startswith("confirmpost:"))
    async def confirm_post(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        pid=int(q.data.split(":")[1])
        with connect() as c:
            row=c.execute("SELECT p.status,d.check_id FROM posts p JOIN days d ON d.id=p.day_id WHERE p.id=?",(pid,)).fetchone()
            if not row or row["status"] not in ("ocr_done","reviewed","confirmed"): return await q.answer("Сначала проверь пост",show_alert=True)
            expected=c.execute("SELECT COUNT(*) FROM members WHERE check_id=?",(row["check_id"],)).fetchone()[0]
            actual=c.execute("SELECT COUNT(*) FROM post_results WHERE post_id=?",(pid,)).fetchone()[0]
            if actual!=expected:
                return await q.answer(f"Не все участники отмечены ({actual}/{expected}). Запусти OCR заново.",show_alert=True)
            c.execute("UPDATE posts SET status='confirmed' WHERE id=?",(pid,))
        await q.message.answer("Результат поста подтверждён администратором и будет учитываться в отчёте.")
        await q.answer("Подтверждено")

    @dp.callback_query(F.data=="nextpost")
    async def nextpost(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data()
        if not d.get("day_id"): return await q.answer("Сначала выбери день",show_alert=True)
        await state.update_data(post_id=None); await state.set_state(Flow.like_author)
        await q.message.answer("Напиши автора следующего видео / поста."); await q.answer()
    @dp.callback_query(F.data=="finishday")
    async def finishday(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data()
        if not d.get("day_id"): return await q.answer("Нет активного дня",show_alert=True)
        with connect() as c: c.execute("UPDATE days SET status='finished' WHERE id=?",(d["day_id"],))
        await state.update_data(day_id=None,post_id=None); await state.set_state(Flow.like_author)
        await q.message.answer("День сохранён. Выбери следующий день или заверши неделю.",reply_markup=days_kb(d["check_id"])); await q.answer()
    @dp.callback_query(F.data.startswith("finish:"))
    async def finishweek(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        cid=int(q.data.split(":")[1])
        with connect() as c:
            c.execute("UPDATE checks SET status='finished' WHERE id=?",(cid,))
            people=c.execute("SELECT nick,rest FROM members WHERE check_id=? ORDER BY nick",(cid,)).fetchall()
            dayrows=c.execute("SELECT id,name FROM days WHERE check_id=? ORDER BY id",(cid,)).fetchall()
            report=["📊 Итог Like Chat — результаты OCR + ручные исправления"]
            unconfirmed=c.execute("SELECT COUNT(*) FROM posts p JOIN days d ON d.id=p.day_id WHERE d.check_id=? AND p.status!='confirmed'",(cid,)).fetchone()[0]
            report.append("В отчёт входят только подтверждённые администратором посты. Неподтверждённые OCR не считаются пропусками.")
            if unconfirmed: report.append(f"🟡 {unconfirmed} постов не подтверждены и исключены из итоговых подсчётов.")
            for person in people:
                if person["rest"]:
                    report.append(f"• {person['nick']} — Rest, не считается отсутствием")
                    continue
                total_like=total_miss=total_posts=0; parts=[]
                for day in dayrows:
                    vals=c.execute("""SELECT COUNT(DISTINCT p.id) checked,
                        COALESCE(SUM(r.liked),0) likes,COALESCE(SUM(r.missed),0) misses
                        FROM posts p LEFT JOIN post_results r ON r.post_id=p.id AND r.nick=?
                        WHERE p.day_id=? AND p.status='confirmed'""",(person["nick"],day["id"])).fetchone()
                    checked=vals["checked"] or 0; likes=vals["likes"] or 0; misses=vals["misses"] or 0
                    total_like+=likes; total_miss+=misses; total_posts+=checked
                    parts.append(f"{day['name'][:3]}: {likes}/{checked} лайков, пропусков {misses}")
                report.append(f"• {person['nick']} — {total_like} лайков, {total_miss} пропусков, постов проверено {total_posts}")
                if parts: report.append("  "+"; ".join(parts))
        await state.clear()
        await q.message.answer("\n".join(report)[:4000],reply_markup=home())
        await q.message.answer("Неделя закрыта и сохранена в архив. OCR может ошибаться: исходные скриншоты и Excel-отчёт доступны в архиве.")
        await q.answer()

    # SUBSCRIPTIONS: one weekly pass, per participant and selected account
    @dp.callback_query(F.data=="subs")
    async def subs_start(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        await state.clear(); await state.set_state(Flow.sub_roster)
        await q.message.answer("🔁 CHAT SUBSCRIPTIONS — новая проверка\nПришли участников построчно в формате:\nник | аккаунт-источник | целевой аккаунт\nПример: Lika | @lika_main | @lika_private\nСтатус целевого аккаунта (открытый/закрытый) будем выбирать отдельно во время проверки каждого участника.")
        await q.answer()
    @dp.message(Flow.sub_roster)
    async def sub_roster(m, state):
        if not is_admin(m.from_user.id): return
        from roster import parse_subscription_roster
        try:
            rows=parse_subscription_roster(m.text or "")
        except ValueError as exc:
            return await m.answer(f"Список не сохранён. Исправь ошибки и отправь его снова:\n{exc}")
        if not rows: return await m.answer("Формат не распознан. Нужны строки: ник | аккаунт-источник | целевой аккаунт")
        label=datetime.now().strftime("Subscriptions • %d.%m.%Y %H:%M")
        with connect() as c:
            cid=c.execute("INSERT INTO checks(kind,label,status,created) VALUES('subs',?,'active',?)",(label,datetime.now().isoformat())).lastrowid
            c.executemany("INSERT INTO sub_people(check_id,nick,source_account,target_account,target_private) VALUES(?,?,?,?,?)",[(cid,*r) for r in rows])
        await state.update_data(sub_check_id=cid,sub_index=0)
        await state.set_state(Flow.sub_person)
        await send_sub_person(m,state)
    async def send_sub_person(m, state):
        d=await state.get_data()
        with connect() as c: people=c.execute("SELECT id,nick,source_account,target_account,target_private FROM sub_people WHERE check_id=? ORDER BY id",(d["sub_check_id"],)).fetchall()
        idx=d.get("sub_index",0)
        if idx>=len(people):
            await state.clear()
            await m.answer("Все участники пройдены. Проверка сохранена в архив. OCR и автоматическое сравнение Following/Followers запускаются при завершении.",reply_markup=home()); return
        p=people[idx]
        await state.update_data(sub_person_id=p["id"],sub_nick=p["nick"],sub_list_type="following",shot_count=0)
        await state.set_state(Flow.sub_photos)
        await m.answer(f"Участник {idx+1}/{len(people)}: {p['nick']}\nИсточник подписок: @{p['source_account']}\nЦелевой аккаунт: @{p['target_account']} ({p['target_private']})\nПришли скриншоты Following или Followers. Перед загрузкой выбери тип списка кнопкой. После загрузки нажми «Следующий участник».",reply_markup=kb([("📤 Following — на кого подписан","subtype:following"),("📥 Followers — кто подписан","subtype:followers"),("➡️ Следующий участник","subnext"),("🏁 Завершить и сохранить","subfinish")]))
    @dp.callback_query(F.data.startswith("subtype:"))
    async def sub_set_type(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        mode=q.data.split(":")[1]
        if mode not in ("following","followers"): return await q.answer("Неверный тип списка",show_alert=True)
        await state.update_data(sub_list_type=mode)
        await q.message.answer("Выбран "+mode+". Загружай соответствующие скриншоты.")
        await q.answer("Режим выбран")

    @dp.message(Flow.sub_photos)
    async def sub_upload(m, state):
        if not is_admin(m.from_user.id): return
        d=await state.get_data()
        if await save_file(m,state,"subperson_"+d.get("sub_list_type","following"),d["sub_person_id"]): return
        await m.answer("Пришли скриншот или нажми «Следующий участник».")
    @dp.callback_query(F.data=="subnext")
    async def subnext(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data(); await state.update_data(sub_index=d.get("sub_index",0)+1); await send_sub_person(q.message,state); await q.answer()
    @dp.callback_query(F.data=="subfinish")
    async def subfinish(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data(); cid=d.get("sub_check_id")
        if not cid: return await q.answer("Нет активной проверки",show_alert=True)
        await q.message.answer("🔍 OCR Following и Followers: извлекаю username и сверяю целевые аккаунты автоматически. Результат OCR предварительный.")
        try:
            from ocr import read_image_text, extract_candidates
            with connect() as c:
                people=c.execute("SELECT id,nick,source_account,target_account FROM sub_people WHERE check_id=? ORDER BY id",(cid,)).fetchall()
                for person in people:
                    states={}; notes=[]
                    target=person["target_account"].lower().lstrip("@").strip()
                    for mode in ("following","followers"):
                        shots=c.execute("SELECT path FROM screenshots WHERE parent_type=? AND parent_id=? ORDER BY id",("subperson_"+mode,person["id"])).fetchall()
                        raw="\n".join(await asyncio.gather(*[asyncio.to_thread(read_image_text,x["path"]) for x in shots])) if shots else ""
                        candidates={x.lower().lstrip("@").strip() for x in extract_candidates(raw)}
                        found=target in candidates
                        states[mode]="да" if found and shots else ("нет" if shots else "не загружено")
                        if shots: notes.append(f"{mode}: {len(shots)} скриншотов, {len(candidates)} usernames OCR")
                    mutual="да" if states["following"]=="да" and states["followers"]=="да" else ("нет" if states["following"]=="нет" or states["followers"]=="нет" else "не вычислено")
                    note="Автоматическое OCR-сопоставление username; обязательно визуально проверить. "+"; ".join(notes)
                    # Re-running OCR replaces the participant'state previous unconfirmed result instead of duplicating archive rows.
                    c.execute("DELETE FROM sub_results WHERE person_id=?",(person["id"],))
                    c.execute("INSERT INTO sub_results(person_id,account,found_following,found_followers,mutual,non_mutual,note) VALUES(?,?,?,?,?,?,?)",
                              (person["id"],person["source_account"],states["following"],states["followers"],mutual,"да" if mutual=="нет" else ("нет" if mutual=="да" else "не вычислено"),note))
        except Exception as exc:
            log.exception("Subscription OCR failed")
            await q.message.answer(f"OCR подписок не выполнен: {exc}. Список и скриншоты сохранены.")
        with connect() as c: c.execute("UPDATE checks SET status='finished' WHERE id=?",(cid,))
        await state.clear()
        await q.message.answer("Сверка завершена. OCR может ошибаться на мелких или обрезанных скриншотах.",reply_markup=home())
        with connect() as c:
            results=c.execute("SELECT p.id,p.nick,p.target_account,r.found_following,r.found_followers,r.mutual,r.note FROM sub_people p LEFT JOIN sub_results r ON r.person_id=p.id WHERE p.check_id=? ORDER BY p.id",(cid,)).fetchall()
        for row in results:
            await q.message.answer(f"👤 {row['nick']} → @{row['target_account']}\nFollowing: {row['found_following'] or 'не проверено'} | Followers: {row['found_followers'] or 'не проверено'}\nВзаимность: {row['mutual'] or 'не вычислено'}\n{row['note'] or ''}\n⚠️ До подтверждения результат предварительный.",reply_markup=kb([("✅ Following: найден","submark:"+str(row["id"])+":following:yes"),("❌ Following: не найден","submark:"+str(row["id"])+":following:no"),("✅ Followers: найден","submark:"+str(row["id"])+":followers:yes"),("❌ Followers: не найден","submark:"+str(row["id"])+":followers:no"),("🟡 Оставить без изменений","submark:"+str(row["id"])+":unknown:unknown"),("🔐 Подтвердить участника","subconfirm:"+str(row["id"]))]))
        await q.answer()

    @dp.callback_query(F.data.startswith("submark:"))
    async def subscription_manual_mark(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        try:
            parts=q.data.split(":")
            person_id=int(parts[1]); field=parts[2]; mark=parts[3]
        except (ValueError,IndexError):
            return await q.answer("Некорректная отметка",show_alert=True)
        columns={"following":"found_following","followers":"found_followers"}
        if field not in columns or mark not in ("yes","no","unknown"):
            return await q.answer("Неизвестный статус",show_alert=True)
        value={"yes":"да","no":"нет","unknown":"не проверено"}[mark]
        with connect() as c:
            row=c.execute("SELECT id,source_account FROM sub_people WHERE id=?",(person_id,)).fetchone()
            if not row: return await q.answer("Участник не найден",show_alert=True)
            result=c.execute("SELECT id FROM sub_results WHERE person_id=? ORDER BY id DESC LIMIT 1",(person_id,)).fetchone()
            if result:
                c.execute(f"UPDATE sub_results SET {columns[field]}=?,note='Отметка исправлена администратором' WHERE id=?",(value,result["id"]))
                vals=c.execute("SELECT found_following,found_followers FROM sub_results WHERE id=?",(result["id"],)).fetchone()
            else:
                initial=("не проверено","не проверено")
                vals=list(initial); vals[0 if field=="following" else 1]=value
                c.execute("INSERT INTO sub_results(person_id,account,found_following,found_followers,mutual,non_mutual,note) VALUES(?,?,?,?,?,?,?)",(person_id,row["source_account"],vals[0],vals[1],"не вычислено","не вычислено","Отметка исправлена администратором"))
                vals=tuple(vals)
            mutual="да" if vals[0]=="да" and vals[1]=="да" else ("нет" if vals[0]=="нет" or vals[1]=="нет" else "не вычислено")
            c.execute("UPDATE sub_results SET mutual=?,non_mutual=?,confirmed=0,note='Результат OCR или ручной проверки; проверь исходные скриншоты' WHERE person_id=?",(mutual,"да" if mutual=="нет" else ("нет" if mutual=="да" else "не вычислено"),person_id))
        await q.answer("Ручная отметка сохранена")
        await q.message.answer(f"Сохранено: {field} = {value}; взаимность: {mutual}")

    @dp.callback_query(F.data.startswith("subconfirm:"))
    async def subscription_confirm(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        person_id=int(q.data.split(":")[1])
        with connect() as c:
            row=c.execute("SELECT id,found_following,found_followers FROM sub_results WHERE person_id=? ORDER BY id DESC LIMIT 1",(person_id,)).fetchone()
            if not row: return await q.answer("Сначала выполни OCR",show_alert=True)
            if row["found_following"] in ("не загружено","не проверено",None) or row["found_followers"] in ("не загружено","не проверено",None): return await q.answer("Проверь оба списка или вручную отметь статус каждого, затем подтверждай.",show_alert=True)
            c.execute("UPDATE sub_results SET confirmed=1,note=COALESCE(note,'') || ' | Подтверждено администратором' WHERE id=?",(row["id"],))
        await q.message.answer("🔐 Результат подписок подтверждён администратором. Он отмечен в архиве.")
        await q.answer("Подтверждено")

    # Archive and downloadable CSV index
    @dp.callback_query(F.data=="archive")
    async def archive(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        await state.clear()
        await q.message.answer("Выбери архив:",reply_markup=archive_kb()); await q.answer()
    @dp.callback_query(F.data.startswith("arch:"))
    async def show_archive(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        parts=q.data.split(":")
        kind=parts[1]
        try: page=max(0,int(parts[2])) if len(parts)>2 else 0
        except ValueError: page=0
        page_size=10
        with connect() as c:
            total=c.execute("SELECT COUNT(*) FROM checks WHERE kind=?",(kind,)).fetchone()[0]
            pages=max(1,(total+page_size-1)//page_size)
            page=min(page,pages-1)
            rows=c.execute("SELECT id,label,status,created FROM checks WHERE kind=? ORDER BY id DESC LIMIT ? OFFSET ?",(kind,page_size,page*page_size)).fetchall()
        title="Архив Like Chat:" if kind=="like" else "Архив подписок:"
        text=title+f" Страница {page+1}/{pages}\n"
        text+="\n".join(f"#{r['id']} • {r['label']} • {r['status']}" for r in rows) or "Архив пока пуст."
        buttons=[[InlineKeyboardButton(text=f"📊 Excel #{r['id']}",callback_data="reportid:"+str(r["id"]))] for r in rows]
        nav=[]
        if page>0: nav.append(InlineKeyboardButton(text="⬅️ Старее",callback_data=f"arch:{kind}:{page-1}"))
        if page+1<pages: nav.append(InlineKeyboardButton(text="Новее ➡️",callback_data=f"arch:{kind}:{page+1}"))
        if nav: buttons.append(nav)
        buttons += [[InlineKeyboardButton(text="📊 Excel последней проверки",callback_data="report:"+kind)],
                    [InlineKeyboardButton(text="📥 Скачать CSV-архив",callback_data="export:"+kind)],
                    [InlineKeyboardButton(text="⬅️ Назад",callback_data="archive")]]
        await q.message.answer(text[:4000],reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        await q.answer()

    @dp.callback_query(F.data.startswith("reportid:"))
    async def report_by_id(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        cid=int(q.data.split(":")[1])
        with connect() as c:
            row=c.execute("SELECT id,label,kind FROM checks WHERE id=?",(cid,)).fetchone()
        if not row: return await q.answer("Проверка не найдена",show_alert=True)
        try:
            from reports import make_report
            data=await asyncio.to_thread(make_report,str(DB),cid,row["kind"])
            await q.message.answer_document(BufferedInputFile(data,filename=f"matsuo_{row['kind']}_check_{cid}.xlsx"),caption=f"Excel-отчёт: {row['label']}\nРезультаты OCR предварительные.")
        except Exception as exc:
            log.exception("Excel report generation failed")
            await q.message.answer(f"Не удалось собрать отчёт: {exc}")
        await q.answer()

    @dp.callback_query(F.data.startswith("report:"))
    async def report_export(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        kind=q.data.split(":")[1]
        with connect() as c:
            row=c.execute("SELECT id,label FROM checks WHERE kind=? ORDER BY id DESC LIMIT 1",(kind,)).fetchone()
        if not row: return await q.answer("В архиве пока нет проверок",show_alert=True)
        try:
            from reports import make_report
            data=await asyncio.to_thread(make_report,str(DB),row["id"],kind)
            filename=f"matsuo_{kind}_check_{row['id']}.xlsx"
            await q.message.answer_document(BufferedInputFile(data,filename=filename),caption=f"Excel-отчёт: {row['label']}\nДанные сохранены из базы. OCR-результаты предварительные.")
        except Exception as exc:
            log.exception("Excel report generation failed")
            await q.message.answer(f"Не удалось собрать Excel-отчёт: {exc}")
        await q.answer()

    @dp.callback_query(F.data.startswith("export:"))
    async def export(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        kind=q.data.split(":")[1]; buf=io.StringIO(); w=csv.writer(buf)
        with connect() as c:
            if kind=="like":
                w.writerow(["check_id","week","day","author","post_status","admin_confirmed","screenshot_count","participant","rest","liked","commented","missed"])
                rows=c.execute("""SELECT ch.id,ch.label,d.name,p.author,p.status,CASE WHEN p.status='confirmed' THEN 'да' ELSE 'нет' END,
                (SELECT COUNT(*) FROM screenshots ss WHERE ss.parent_type='post' AND ss.parent_id=p.id),
                m.nick,m.rest,r.liked,r.commented,r.missed
                FROM checks ch LEFT JOIN days d ON d.check_id=ch.id LEFT JOIN posts p ON p.day_id=d.id
                LEFT JOIN members m ON m.check_id=ch.id LEFT JOIN post_results r ON r.post_id=p.id
                WHERE ch.kind='like' ORDER BY ch.id,d.id,p.id,m.id""").fetchall()
            else:
                w.writerow(["check_id","week","participant","source_account","target_account","target_private","checked_screenshots","following","followers","mutual","non_mutual","admin_confirmed","notes"])
                rows=c.execute("""SELECT ch.id,ch.label,sp.nick,sp.source_account,sp.target_account,sp.target_private,
                (SELECT COUNT(*) FROM screenshots ss WHERE ss.parent_type IN ('subperson_following','subperson_followers') AND ss.parent_id=sp.id),
                sr.found_following,sr.found_followers,sr.mutual,sr.non_mutual,CASE WHEN sr.confirmed=1 THEN 'да' ELSE 'нет' END,sr.note
                FROM checks ch LEFT JOIN sub_people sp ON sp.check_id=ch.id LEFT JOIN sub_results sr ON sr.person_id=sp.id
                WHERE ch.kind='subs' ORDER BY ch.id,sp.id""").fetchall()
            for r in rows: w.writerow(list(r))
        data=buf.getvalue().encode("utf-8-sig")
        await q.message.answer_document(BufferedInputFile(data,filename=f"matsuo_{kind}_archive.csv"),caption="Экспорт архива CSV. Это сохраненные данные, а не распознанные результаты."); await q.answer()

    await dp.start_polling(bot)
if __name__=="__main__": asyncio.run(main())
