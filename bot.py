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
    review=State(); rest_input=State()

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
        CREATE TABLE IF NOT EXISTS rest_periods(id INTEGER PRIMARY KEY,check_id INTEGER,member_id INTEGER,start_date TEXT,end_date TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS sub_pair_results(id INTEGER PRIMARY KEY,person_id INTEGER,checking_role TEXT,checking_account TEXT,target_person_id INTEGER,target_account TEXT,found TEXT NOT NULL DEFAULT 'не проверено',confirmed INTEGER NOT NULL DEFAULT 0,note TEXT);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_sub_pair_unique ON sub_pair_results(person_id,checking_role,target_person_id);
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
        await m.answer("❤️ LIKE CHAT — новая недельная проверка\nПришли скриншот списка участников или текстовый список. OCR распознает ники, затем ты проверишь и отправишь подтверждённый список. РЕСТ укажем в конце недели.", reply_markup=home())

    @dp.message(F.text == "🔁 Chat Subscriptions")
    async def subs_menu(m, state):
        if not is_admin(m.from_user.id):
            return await m.answer("Доступ только администратору.")
        await state.clear()
        await state.set_state(Flow.sub_roster)
        await m.answer("🔁 CHAT SUBSCRIPTIONS — новая проверка\nПришли скриншот таблицы, где в каждой строке видны ник, аккаунт для подписок и аккаунт для сбора подписок, либо текстом: ник | аккаунт для подписок | аккаунт для сбора подписок. OCR покажет результат для подтверждения.", reply_markup=home())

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
        await q.message.answer("❤️ LIKE CHAT — новая недельная проверка\nПришли список участников одним сообщением, по одному на строку. РЕСТ укажем в конце недели перед итоговым расчётом.")
        await q.answer()
    @dp.message(Flow.like_roster)
    async def like_roster(m, state):
        if not is_admin(m.from_user.id): return
        roster_text=m.text or ""
        if m.photo or (m.document and (m.document.mime_type or "").startswith("image/")):
            file=m.photo[-1] if m.photo else m.document
            temp=FILES/f"roster_like_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.jpg"
            try:
                await bot.download(file,destination=temp)
                from roster_ocr import read_like_roster_image
                detected,_=await asyncio.to_thread(read_like_roster_image,str(temp))
                preview="\\n".join(detected)
                await m.answer("📸 OCR распознал ники:\\n"+"\\n".join(f"• {n}" for n in detected)+"\\n\\nПроверь и отправь подтверждённый или исправленный список текстом — после этого начнётся проверка.")
                await state.update_data(ocr_roster_preview=preview)
                return
            except Exception as exc:
                return await m.answer(f"OCR не смог распознать список: {exc}. Попробуй более чёткий скриншот или отправь ники текстом.")
            finally:
                temp.unlink(missing_ok=True)
        from roster import parse_like_roster
        try:
            names=parse_like_roster(roster_text)
        except ValueError as exc:
            return await m.answer(f"Список не сохранён. Исправь ошибки и отправь его снова:\n{exc}")
        if not names: return await m.answer("Не вижу участников. Отправь никнеймы построчно.")
        label=datetime.now().strftime("Like Chat • %d.%m.%Y %H:%M")
        with connect() as c:
            cid=c.execute("INSERT INTO checks(kind,label,status,created) VALUES('like',?,'active',?)",(label,datetime.now().isoformat())).lastrowid
            c.executemany("INSERT INTO members(check_id,nick,rest) VALUES(?,?,0)",[(cid,n) for n,r in names])
        await state.update_data(check_id=cid,day_id=None,post_id=None)
        await state.set_state(Flow.like_author)
        await m.answer(f"Список сохранён: {len(names)} участников. РЕСТ укажем в конце недели.\nНачинаем проверку. Выбери первый день:",reply_markup=days_kb(cid))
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
                weekday_names={"Понедельник":0,"Вторник":1,"Среда":2,"Четверг":3,"Пятница":4,"Суббота":5,"Воскресенье":6}
                today=datetime.now().date()
                monday=today.fromordinal(today.toordinal()-today.weekday())
                day_date=today.fromordinal(monday.toordinal()+weekday_names[name]).isoformat()
                did=c.execute("INSERT INTO days(check_id,name,date,status) VALUES(?,?,?,'active')",(d["check_id"],name,day_date)).lastrowid
                day_note=f"День создан: {day_date}."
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
            roster_names=[r["nick"] for r in roster]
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
                liked=int(r["nick"] in matched)
                missed=int(not liked)
                note=("OCR-предположение: "+uncertain[r["nick"]] if r["nick"] in uncertain else
                      ("Найдено в OCR" if liked else "Не найдено в OCR; требуется ручная проверка"))
                c.execute("INSERT INTO post_results(post_id,nick,liked,commented,missed,note) VALUES(?,?,?,0,?,?)",
                          (d["post_id"],r["nick"],liked,missed,note))
            c.execute("UPDATE posts SET status='ocr_done' WHERE id=?",(d["post_id"],))
        lines=[f"Распознано скриншотов: {len(shots)}",f"Совпадений по списку: {len(matched)}"]
        lines.append("❤️ Найдены: "+(", ".join(sorted(matched)) if matched else "никого"))
        absent=[r["nick"] for r in roster if r["nick"] not in matched and r["nick"] not in uncertain]
        if absent: lines.append("⚠️ Не найдены (проверь вручную): "+", ".join(absent[:60]))
        if uncertain: lines.append("🟡 Возможные OCR-ошибки: "+", ".join(f"{n}≈{v}" for n,v in list(uncertain.items())[:30]))
        lines.append("Важно: OCR может ошибаться. Результат сохранён как предварительный, исходные скриншоты доступны в архиве.")
        await q.message.answer("\n".join(lines),reply_markup=kb([("📝 Проверить/исправить отметки","review:"+str(d["post_id"])),("🔐 Подтвердить пост","confirmpost:"+str(d["post_id"])),("➕ Следующий пост","nextpost"),("✅ Завершить день","finishday")]))
        await q.answer()

    def review_keyboard(post_id, roster):
        buttons=[]
        for r in roster:
            mark="РЕСТ" if r["rest"] else ("❤️" if r["liked"] else "❌")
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
        await q.message.answer("Ручная проверка: нажми на участника, чтобы переключить отметку лайка. РЕСТ нельзя менять.",reply_markup=review_keyboard(pid,rows))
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
            if row["rest"]: return await q.answer("Старый статус РЕСТ нельзя изменить здесь",show_alert=True)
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
            row=c.execute("SELECT id,kind FROM checks WHERE id=?",(cid,)).fetchone()
            if not row or row["kind"]!="like": return await q.answer("Проверка не найдена",show_alert=True)
        await state.clear()
        await state.update_data(rest_check_id=cid)
        await state.set_state(Flow.rest_input)
        await q.message.answer("Перед итоговым расчётом укажи периоды РЕСТА. Формат — одна строка на каждый период:\nник | ДД.ММ.ГГГГ | ДД.ММ.ГГГГ\nПример: Лика | 02.12.2026 | 04.12.2026\nЕсли никто не был в РЕСТЕ, отправь «нет». Даты считаются включительно.\nУчастник в РЕСТЕ не считается пропустившим активность в эти даты.")
        await q.answer()

    @dp.message(Flow.rest_input)
    async def save_rest_periods(m, state):
        if not is_admin(m.from_user.id): return
        d=await state.get_data(); cid=d.get("rest_check_id")
        if not cid: return await m.answer("Не найдена активная недельная проверка.")
        raw=(m.text or "").strip()
        periods=[]
        if raw.casefold() not in ("нет","нету","-","no"):
            with connect() as c:
                people=c.execute("SELECT id,nick FROM members WHERE check_id=?",(cid,)).fetchall()
            by_nick={p["nick"].casefold():p for p in people}
            errors=[]
            for line_no,line in enumerate(raw.splitlines(),1):
                if not line.strip(): continue
                parts=[x.strip() for x in line.split("|")]
                if len(parts)!=3:
                    errors.append(f"Строка {line_no}: нужно «ник | ДД.ММ.ГГГГ | ДД.ММ.ГГГГ»."); continue
                person=by_nick.get(parts[0].lstrip("@").casefold())
                if not person:
                    errors.append(f"Строка {line_no}: участник «{parts[0]}» не найден."); continue
                try:
                    start=datetime.strptime(parts[1],"%d.%m.%Y").date()
                    end=datetime.strptime(parts[2],"%d.%m.%Y").date()
                except ValueError:
                    errors.append(f"Строка {line_no}: проверь даты, формат ДД.ММ.ГГГГ."); continue
                if end<start:
                    errors.append(f"Строка {line_no}: дата окончания раньше даты начала."); continue
                periods.append((person["id"],start.isoformat(),end.isoformat()))
            if errors: return await m.answer("Периоды не сохранены. Исправь ошибки:\n"+"\n".join(errors))
        with connect() as c:
            c.execute("DELETE FROM rest_periods WHERE check_id=?",(cid,))
            c.executemany("INSERT INTO rest_periods(check_id,member_id,start_date,end_date,created) VALUES(?,?,?,?,?)",
                [(cid,mid,start,end,datetime.now().isoformat()) for mid,start,end in periods])
            c.execute("UPDATE checks SET status='finished' WHERE id=?",(cid,))
            people=c.execute("SELECT id,nick FROM members WHERE check_id=? ORDER BY nick",(cid,)).fetchall()
            dayrows=c.execute("SELECT id,name,date FROM days WHERE check_id=? ORDER BY date,id",(cid,)).fetchall()
            unconfirmed=c.execute("SELECT COUNT(*) FROM posts p JOIN days d ON d.id=p.day_id WHERE d.check_id=? AND p.status!='confirmed'",(cid,)).fetchone()[0]
            report=["📊 Итог Like Chat — результаты OCR и ручных подтверждений",
                "В отчёт входят только подтверждённые администратором посты. Неподтверждённые посты не считаются пропусками."]
            if unconfirmed: report.append(f"🟡 {unconfirmed} постов не подтверждены и исключены из итоговых подсчётов.")
            if periods:
                report.append("Периоды РЕСТА:")
                for mid,start,end in periods:
                    nick=next(p["nick"] for p in people if p["id"]==mid)
                    report.append(f"• {nick}: {datetime.fromisoformat(start).strftime('%d.%m.%Y')}–{datetime.fromisoformat(end).strftime('%d.%m.%Y')}")
            else: report.append("РЕСТ: никто не указан.")
            for person in people:
                total_like=total_miss=total_posts=0; parts=[]; rest_days=[]
                for day in dayrows:
                    is_rest=c.execute("SELECT 1 FROM rest_periods WHERE check_id=? AND member_id=? AND start_date<=? AND end_date>=? LIMIT 1",
                        (cid,person["id"],day["date"],day["date"])).fetchone() is not None
                    if is_rest:
                        rest_days.append(day["date"]); parts.append(f"{day['name'][:3]}: РЕСТ"); continue
                    vals=c.execute("""SELECT COUNT(DISTINCT p.id) checked,
                        COALESCE(SUM(r.liked),0) likes,COALESCE(SUM(r.missed),0) misses
                        FROM posts p LEFT JOIN post_results r ON r.post_id=p.id AND r.nick=?
                        WHERE p.day_id=? AND p.status='confirmed'""",(person["nick"],day["id"])).fetchone()
                    checked=vals["checked"] or 0; likes=vals["likes"] or 0; misses=vals["misses"] or 0
                    total_like+=likes; total_miss+=misses; total_posts+=checked
                    parts.append(f"{day['name'][:3]}: {likes}/{checked} лайков, пропусков {misses}")
                rest_text=", ".join(datetime.fromisoformat(x).strftime("%d.%m") for x in rest_days) or "нет"
                report.append(f"• {person['nick']} — {total_like} лайков, {total_miss} пропусков, постов {total_posts}; РЕСТ: {rest_text}")
                if parts: report.append("  "+"; ".join(parts))
        await state.clear()
        await m.answer("\n".join(report)[:4000],reply_markup=home())
        await m.answer("Неделя закрыта и сохранена в архив. Периоды РЕСТА и результаты доступны в Excel-отчёте.")

    # SUBSCRIPTIONS: both participant accounts' Following lists are checked
    # against the collection accounts of all other participants.
    @dp.callback_query(F.data=="subs")
    async def subs_start(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        await state.clear(); await state.set_state(Flow.sub_roster)
        await q.message.answer("🔁 CHAT SUBSCRIPTIONS — новая проверка\nПришли участников построчно в формате:\nник | аккаунт, с которого подписывается | аккаунт для сбора подписок\nПример: Лика | @lika_main | @lika_follow\nУ каждого участника будут проверяться оба аккаунта. Для каждого загружается именно Following (Подписки).")
        await q.answer()

    @dp.message(Flow.sub_roster)
    async def sub_roster(m, state):
        if not is_admin(m.from_user.id): return
        roster_text=m.text or ""
        if m.photo or (m.document and (m.document.mime_type or "").startswith("image/")):
            file=m.photo[-1] if m.photo else m.document
            temp=FILES/f"roster_subs_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.jpg"
            try:
                await bot.download(file,destination=temp)
                from roster_ocr import read_subscription_roster_image
                rows,_=await asyncio.to_thread(read_subscription_roster_image,str(temp))
                preview="\\n".join(" | ".join(row[:3]) for row in rows)
                await m.answer("📸 OCR распознал строки участников:\\n"+"\\n".join(f"• {' | '.join(row[:3])}" for row in rows)+"\\n\\nПроверь и отправь подтверждённый или исправленный список текстом, чтобы начать проверку.")
                await state.update_data(ocr_sub_roster_preview=preview)
                return
            except Exception as exc:
                return await m.answer(f"OCR не смог распознать таблицу: {exc}. Нужны три значения в каждой строке или отправь список текстом.")
            finally:
                temp.unlink(missing_ok=True)
        from roster import parse_subscription_roster
        try: rows=parse_subscription_roster(roster_text)
        except ValueError as exc: return await m.answer(f"Список не сохранён. Исправь ошибки и отправь его снова:\n{exc}")
        if not rows: return await m.answer("Формат не распознан. Нужны строки: ник | аккаунт для подписок | аккаунт для сбора подписок")
        label=datetime.now().strftime("Subscriptions • %d.%m.%Y %H:%M")
        with connect() as c:
            cid=c.execute("INSERT INTO checks(kind,label,status,created) VALUES('subs',?,'active',?)",(label,datetime.now().isoformat())).lastrowid
            c.executemany("INSERT INTO sub_people(check_id,nick,source_account,target_account,target_private) VALUES(?,?,?,?,?)",
                [(cid,n,source,target,"не используется") for n,source,target,*_ in rows])
        await state.update_data(sub_check_id=cid,sub_index=0,sub_list_type="source")
        await state.set_state(Flow.sub_photos)
        await send_sub_person(m,state)

    async def send_sub_person(m, state):
        d=await state.get_data()
        with connect() as c:
            people=c.execute("SELECT id,nick,source_account,target_account FROM sub_people WHERE check_id=? ORDER BY id",(d["sub_check_id"],)).fetchall()
        idx=d.get("sub_index",0)
        if idx>=len(people): return await m.answer("Все участники пройдены. Нажми «Завершить проверку», чтобы запустить сравнение.")
        p=people[idx]; role=d.get("sub_list_type","source")
        account=p["source_account"] if role=="source" else p["target_account"]
        await state.update_data(sub_person_id=p["id"],sub_nick=p["nick"],sub_list_type=role,shot_count=0)
        await state.set_state(Flow.sub_photos)
        with connect() as c:
            counts={r["parent_type"]:r["n"] for r in c.execute("SELECT parent_type,COUNT(*) n FROM screenshots WHERE parent_id=? AND parent_type IN ('subperson_source','subperson_target') GROUP BY parent_type",(p["id"],)).fetchall()}
        await m.answer(f"Участник {idx+1}/{len(people)}: {p['nick']}\nАккаунт для подписок: @{p['source_account']} ({counts.get('subperson_source',0)} скрин.)\nАккаунт для сбора подписок: @{p['target_account']} ({counts.get('subperson_target',0)} скрин.)\n\nСейчас загружаем Following аккаунта @{account}. Отправь все скриншоты списка, затем переключись на второй аккаунт.",reply_markup=kb([
            ("📤 Скриншоты аккаунта для подписок","subtype:source"),
            ("📥 Скриншоты аккаунта для сбора","subtype:target"),
            ("➡️ Следующий участник","subnext"),
            ("🏁 Завершить проверку","subfinish")]))

    @dp.callback_query(F.data.startswith("subtype:"))
    async def sub_set_type(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        role=q.data.split(":")[1]
        if role not in ("source","target"): return await q.answer("Неверный тип аккаунта",show_alert=True)
        await state.update_data(sub_list_type=role,shot_count=0)
        d=await state.get_data()
        with connect() as c: p=c.execute("SELECT source_account,target_account FROM sub_people WHERE id=?",(d.get("sub_person_id"),)).fetchone()
        if not p: return await q.answer("Участник не найден",show_alert=True)
        account=p["source_account"] if role=="source" else p["target_account"]
        await q.message.answer(f"Теперь загружай скриншоты Following аккаунта @{account}.")
        await q.answer("Аккаунт выбран")

    @dp.message(Flow.sub_photos)
    async def sub_upload(m, state):
        if not is_admin(m.from_user.id): return
        d=await state.get_data(); role=d.get("sub_list_type","source")
        if await save_file(m,state,"subperson_"+role,d["sub_person_id"]): return
        await m.answer("Пришли скриншоты Following выбранного аккаунта или переключись на второй аккаунт.")

    @dp.callback_query(F.data=="subnext")
    async def subnext(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data(); pid=d.get("sub_person_id")
        if not pid: return await q.answer("Участник не выбран",show_alert=True)
        with connect() as c:
            counts={r["parent_type"]:r["n"] for r in c.execute("SELECT parent_type,COUNT(*) n FROM screenshots WHERE parent_id=? AND parent_type IN ('subperson_source','subperson_target') GROUP BY parent_type",(pid,)).fetchall()}
        if not counts.get("subperson_source") or not counts.get("subperson_target"):
            return await q.answer("Нужны скриншоты Following обоих аккаунтов участника.",show_alert=True)
        await state.update_data(sub_index=d.get("sub_index",0)+1,sub_list_type="source")
        await send_sub_person(q.message,state); await q.answer()

    def pair_keyboard(rows, person_id):
        buttons=[]
        for r in rows:
            mark="✅" if r["found"]=="да" else ("❌" if r["found"]=="нет" else "🟡")
            prefix="Источник" if r["checking_role"]=="source" else "Сбор"
            buttons.append((f"{mark} {prefix}: @{r['target_account']} — изменить","subpair:"+str(r["id"])))
        buttons.append(("🔐 Подтвердить аккаунт для подписок","subpairconfirm:"+str(person_id)+":source"))
        buttons.append(("🔐 Подтвердить аккаунт для сбора","subpairconfirm:"+str(person_id)+":target"))
        return kb(buttons)

    @dp.callback_query(F.data=="subfinish")
    async def subfinish(q, state):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        d=await state.get_data(); cid=d.get("sub_check_id")
        if not cid: return await q.answer("Нет активной проверки",show_alert=True)
        with connect() as c:
            people=c.execute("SELECT id,nick,source_account,target_account FROM sub_people WHERE check_id=? ORDER BY id",(cid,)).fetchall()
            missing=[]
            for person in people:
                for role in ("source","target"):
                    n=c.execute("SELECT COUNT(*) FROM screenshots WHERE parent_type=? AND parent_id=?",("subperson_"+role,person["id"])).fetchone()[0]
                    if not n: missing.append(f"{person['nick']} ({role})")
        if missing: return await q.answer("Не загружены скриншоты Following для: "+", ".join(missing[:8]),show_alert=True)
        await q.message.answer("🔍 Проверяю Following обоих аккаунтов каждого участника. Для каждого списка ищу аккаунты для сбора подписок остальных участников. OCR-результаты предварительные.")
        await q.answer("Запускаю OCR")
        try:
            from ocr import read_image_text, extract_candidates
            with connect() as c:
                c.execute("DELETE FROM sub_pair_results WHERE person_id IN (SELECT id FROM sub_people WHERE check_id=?)",(cid,))
                for person in people:
                    targets=[x for x in people if x["id"]!=person["id"]]
                    for role,account in (("source",person["source_account"]),("target",person["target_account"])):
                        shots=c.execute("SELECT path FROM screenshots WHERE parent_type=? AND parent_id=? ORDER BY id",("subperson_"+role,person["id"])).fetchall()
                        texts=[]
                        for shot in shots:
                            texts.append(await asyncio.to_thread(read_image_text,shot["path"]))
                        candidates={x.casefold().lstrip("@").strip() for x in extract_candidates("\n".join(texts))}
                        for target in targets:
                            target_name=target["target_account"].casefold().lstrip("@").strip()
                            found="да" if target_name in candidates else "нет"
                            c.execute("""INSERT INTO sub_pair_results(person_id,checking_role,checking_account,target_person_id,target_account,found,confirmed,note)
                                VALUES(?,?,?,?,?,?,0,?)""",(person["id"],role,account,target["id"],target["target_account"],found,
                                f"OCR по {len(shots)} скриншотам Following; требуется визуальная проверка"))
                c.execute("UPDATE checks SET status='awaiting_confirmation' WHERE id=?",(cid,))
        except Exception as exc:
            log.exception("Subscription OCR failed")
            await q.message.answer(f"OCR подписок не выполнен: {exc}. Список и скриншоты сохранены; попробуй завершить проверку ещё раз.")
            return
        await state.clear()
        await q.message.answer("Распознавание завершено. Кнопки переключают найдено/не найдено для каждой пары. Отдельно подтверди оба аккаунта участника.")
        with connect() as c:
            people=c.execute("SELECT id,nick,source_account,target_account FROM sub_people WHERE check_id=? ORDER BY id",(cid,)).fetchall()
            for person in people:
                rows=c.execute("SELECT id,target_account,checking_role,found FROM sub_pair_results WHERE person_id=? ORDER BY checking_role,target_account",(person["id"],)).fetchall()
                await q.message.answer(f"{person['nick']}\nАккаунт для подписок: @{person['source_account']}\nАккаунт для сбора: @{person['target_account']}\nПроверь пары по двум спискам Following.",reply_markup=pair_keyboard(rows,person["id"]))
                await asyncio.sleep(1.05)

    @dp.callback_query(F.data.startswith("subpair:"))
    async def subscription_pair_toggle(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        try: pair_id=int(q.data.split(":")[1])
        except (ValueError,IndexError): return await q.answer("Некорректная пара",show_alert=True)
        with connect() as c:
            row=c.execute("SELECT r.id,r.person_id,r.checking_role,r.found,p.check_id FROM sub_pair_results r JOIN sub_people p ON p.id=r.person_id WHERE r.id=?",(pair_id,)).fetchone()
            if not row: return await q.answer("Пара не найдена",show_alert=True)
            value="нет" if row["found"]=="да" else "да"
            c.execute("UPDATE sub_pair_results SET found=?,confirmed=0,note='Отметка проверена/исправлена администратором' WHERE id=?",(value,pair_id))
            c.execute("UPDATE checks SET status='awaiting_confirmation' WHERE id=?",(row["check_id"],))
            rows=c.execute("SELECT id,target_account,checking_role,found FROM sub_pair_results WHERE person_id=? AND checking_role=? ORDER BY target_account",(row["person_id"],row["checking_role"])).fetchall()
        await q.message.edit_reply_markup(reply_markup=pair_keyboard(rows,row["person_id"]))
        await q.answer("Отметка изменена: "+value)

    @dp.callback_query(F.data.startswith("subpairconfirm:"))
    async def subscription_account_confirm(q):
        if not is_admin(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
        try: _,person_id,role=q.data.split(":"); person_id=int(person_id)
        except ValueError: return await q.answer("Некорректная команда",show_alert=True)
        if role not in ("source","target"): return await q.answer("Неизвестный аккаунт",show_alert=True)
        with connect() as c:
            rows=c.execute("SELECT id,found FROM sub_pair_results WHERE person_id=? AND checking_role=?",(person_id,role)).fetchall()
            if not rows: return await q.answer("Нет результатов для подтверждения",show_alert=True)
            if any(r["found"]=="не проверено" for r in rows): return await q.answer("Есть непроверенные пары",show_alert=True)
            c.execute("UPDATE sub_pair_results SET confirmed=1 WHERE person_id=? AND checking_role=?",(person_id,role))
            check_id=c.execute("SELECT check_id FROM sub_people WHERE id=?",(person_id,)).fetchone()["check_id"]
            pending=c.execute("SELECT COUNT(*) FROM sub_pair_results r JOIN sub_people p ON p.id=r.person_id WHERE p.check_id=? AND r.confirmed=0",(check_id,)).fetchone()[0]
            if pending==0: c.execute("UPDATE checks SET status='finished' WHERE id=?",(check_id,))
        await q.message.answer(f"Результат {role} аккаунта подтверждён. "+("Вся проверка подтверждена и закрыта." if pending==0 else f"Осталось подтвердить пар: {pending}."))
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
