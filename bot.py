import asyncio, logging, os, sqlite3
from datetime import datetime
from pathlib import Path
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv
load_dotenv()
TOKEN=os.getenv('BOT_TOKEN',''); ADMIN_ID=int(os.getenv('ADMIN_ID','0'))
DB=Path('data/checker.sqlite3'); UP=Path('uploads'); DB.parent.mkdir(parents=True,exist_ok=True); UP.mkdir(exist_ok=True)
logging.basicConfig(level=logging.INFO)
class Flow(StatesGroup): author=State(); photos=State()
def conn(): return sqlite3.connect(DB)
def init():
 with conn() as c:
  c.execute('CREATE TABLE IF NOT EXISTS weeks(id INTEGER PRIMARY KEY,label TEXT,status TEXT)')
  c.execute('CREATE TABLE IF NOT EXISTS days(id INTEGER PRIMARY KEY,week_id INTEGER,name TEXT,status TEXT)')
  c.execute('CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY,day_id INTEGER,author TEXT,status TEXT)')
  c.execute('CREATE TABLE IF NOT EXISTS shots(id INTEGER PRIMARY KEY,post_id INTEGER,file_id TEXT,path TEXT,created_at TEXT)')
def admin(uid): return ADMIN_ID and uid==ADMIN_ID
def kb(rows): return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t,callback_data=d)] for t,d in rows])
def home(): return kb([('➕ Начать неделю','weeknew'),('📋 Последние проверки','history')])
def days(): return kb([(x,'day:'+x) for x in ['Понедельник','Вторник','Среда','Четверг','Пятница','Суббота','Воскресенье']]+[('🏁 Закончить неделю','weekend')])
def posts(): return kb([('▶️ Сохранить скриншоты поста','postdone'),('➕ Следующий пост','postnext'),('✅ Закончить день','dayend')])
async def main():
 if not TOKEN or not ADMIN_ID: raise RuntimeError('Заполни BOT_TOKEN и ADMIN_ID в .env')
 init(); bot=Bot(TOKEN); dp=Dispatcher(storage=MemoryStorage())
 @dp.message(CommandStart())
 async def start(m):
  if admin(m.from_user.id): await m.answer('Matsuo Like Chat Checker — админ-панель',reply_markup=home())
  else: await m.answer('Бот доступен только администратору.')
 @dp.message(Command('id'))
 async def uid(m): await m.answer(f'Telegram ID: {m.from_user.id}')
 @dp.callback_query(F.data=='weeknew')
 async def newweek(q,s):
  if not admin(q.from_user.id): return await q.answer('Нет доступа',show_alert=True)
  label=datetime.now().strftime('Неделя %d.%m.%Y')
  with conn() as c: wid=c.execute('INSERT INTO weeks(label,status) VALUES (?,?)',(label,'active')).lastrowid
  await s.update_data(week=wid,day=None,post=None); await q.message.answer(f'{label} создана. Выбери день:',reply_markup=days()); await q.answer()
 @dp.callback_query(F.data.startswith('day:'))
 async def day(q,s):
  if not admin(q.from_user.id): return await q.answer('Нет доступа',show_alert=True)
  d=await s.get_data();
  if not d.get('week'): return await q.answer('Сначала начни неделю',show_alert=True)
  name=q.data[4:]
  with conn() as c: did=c.execute('INSERT INTO days(week_id,name,status) VALUES (?,?,?)',(d['week'],name,'active')).lastrowid
  await s.update_data(day=did); await s.set_state(Flow.author); await q.message.answer(f'{name}: отправь username автора первого поста.'); await q.answer()
 @dp.message(Flow.author)
 async def author(m,s):
  if not admin(m.from_user.id): return
  name=(m.text or '').strip().lstrip('@')
  if not name: return await m.answer('Пришли username автора текстом.')
  d=await s.get_data()
  with conn() as c: pid=c.execute('INSERT INTO posts(day_id,author,status) VALUES (?,?,?)',(d['day'],name,'collecting')).lastrowid
  await s.update_data(post=pid,count=0); await s.set_state(Flow.photos); await m.answer(f'Пост @{name} добавлен. Присылай скриншоты по одному или альбомом. После загрузки нажми кнопку.',reply_markup=posts())
 @dp.message(Flow.photos,F.photo)
 async def photo(m,s):
  if not admin(m.from_user.id): return
  d=await s.get_data(); p=m.photo[-1]; file=UP/f'post{d["post"]}_{datetime.now().strftime("%Y%m%d_%H%M%S_%f")}.jpg'; await m.bot.download(p,destination=file)
  with conn() as c: c.execute('INSERT INTO shots(post_id,file_id,path,created_at) VALUES (?,?,?,?)',(d['post'],p.file_id,str(file),datetime.now().isoformat()))
  n=d.get('count',0)+1; await s.update_data(count=n); await m.answer(f'Скриншот сохранён. Всего в посте: {n}.')
 @dp.callback_query(F.data=='postdone')
 async def done(q,s):
  if not admin(q.from_user.id): return await q.answer('Нет доступа',show_alert=True)
  d=await s.get_data()
  if d.get('post'):
   with conn() as c: c.execute('UPDATE posts SET status=? WHERE id=?',('uploaded',d['post']))
  await q.message.answer('Пост и скриншоты сохранены. Распознавание ещё не подключено — следующий этап.',reply_markup=posts()); await q.answer()
 @dp.callback_query(F.data=='postnext')
 async def nextpost(q,s):
  if not admin(q.from_user.id): return await q.answer('Нет доступа',show_alert=True)
  if not (await s.get_data()).get('day'): return await q.answer('Сначала выбери день',show_alert=True)
  await s.set_state(Flow.author); await q.message.answer('Отправь username автора следующего поста.'); await q.answer()
 @dp.callback_query(F.data=='dayend')
 async def endday(q,s):
  if not admin(q.from_user.id): return await q.answer('Нет доступа',show_alert=True)
  d=await s.get_data()
  if d.get('day'):
   with conn() as c: c.execute('UPDATE days SET status=? WHERE id=?',('finished',d['day']))
  await s.update_data(day=None,post=None); await s.set_state(Flow.author); await q.message.answer('День закрыт. Выбери следующий день или закончи неделю:',reply_markup=days()); await q.answer()
 @dp.callback_query(F.data=='weekend')
 async def endweek(q,s):
  if not admin(q.from_user.id): return await q.answer('Нет доступа',show_alert=True)
  d=await s.get_data()
  if d.get('week'):
   with conn() as c: c.execute('UPDATE weeks SET status=? WHERE id=?',('finished',d['week']))
  await s.clear(); await q.message.answer('Неделя закрыта, записи и скриншоты сохранены. Отчёт добавим следующим этапом.',reply_markup=home()); await q.answer()
 @dp.callback_query(F.data=='history')
 async def history(q):
  if not admin(q.from_user.id): return await q.answer('Нет доступа',show_alert=True)
  with conn() as c: rows=c.execute('SELECT id,label,status FROM weeks ORDER BY id DESC LIMIT 10').fetchall()
  await q.message.answer('Проверки:\n'+('\n'.join(f'#{a} {b} — {z}' for a,b,z in rows) if rows else 'Пока нет недель.')); await q.answer()
 await dp.start_polling(bot)
if __name__=='__main__': asyncio.run(main())
