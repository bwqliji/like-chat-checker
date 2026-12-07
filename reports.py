"""Excel report builder for Matsuo Checker. All results are explicitly marked preliminary.""" 
import sqlite3
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

def make_report(db_path, check_id, kind="like"):
    con=sqlite3.connect(db_path); con.row_factory=sqlite3.Row
    check=con.execute("SELECT id,label,kind,status,created FROM checks WHERE id=?",(check_id,)).fetchone()
    if not check: raise ValueError("Проверка не найдена")
    wb=Workbook(); ws=wb.active; ws.title="Сводка"
    ws.append(["MATSUO CHECKER — ПРЕДВАРИТЕЛЬНЫЙ ОТЧЁТ"])
    ws.append(["Проверка",check["label"]]); ws.append(["Статус",check["status"]])
    ws.append(["Важно","OCR-результаты предварительные; спорные совпадения требуют ручного подтверждения."])
    if kind=="like":
        confirmed=con.execute("SELECT COUNT(*) FROM posts p JOIN days d ON d.id=p.day_id WHERE d.check_id=? AND p.status='confirmed'",(check_id,)).fetchone()[0]
        pending=con.execute("SELECT COUNT(*) FROM posts p JOIN days d ON d.id=p.day_id WHERE d.check_id=? AND p.status!='confirmed'",(check_id,)).fetchone()[0]
        ws.append(["Постов подтверждено администратором",confirmed])
        ws.append(["Постов ожидают подтверждения",pending])
        rest_people=con.execute("SELECT COUNT(DISTINCT member_id) FROM rest_periods WHERE check_id=?",(check_id,)).fetchone()[0]
        rest_count=con.execute("SELECT COUNT(*) FROM rest_periods WHERE check_id=?",(check_id,)).fetchone()[0]
        ws.append(["Участников с периодами РЕСТА",rest_people])
        ws.append(["Периодов РЕСТА",rest_count])
    else:
        confirmed=con.execute("SELECT COUNT(*) FROM sub_results r JOIN sub_people p ON p.id=r.person_id WHERE p.check_id=? AND r.confirmed=1",(check_id,)).fetchone()[0]
        pending=con.execute("SELECT COUNT(*) FROM sub_people p LEFT JOIN sub_results r ON r.person_id=p.id WHERE p.check_id=? AND COALESCE(r.confirmed,0)=0",(check_id,)).fetchone()[0]
        ws.append(["Участников подтверждено администратором",confirmed])
        ws.append(["Участников ожидают подтверждения",pending])
    ws.freeze_panes="A7"
    if kind=="like":
        people=con.execute("SELECT nick,rest FROM members WHERE check_id=? ORDER BY nick",(check_id,)).fetchall()
        days=con.execute("SELECT id,name,date FROM days WHERE check_id=? ORDER BY id",(check_id,)).fetchall()
        ws2=wb.create_sheet("Участники по дням")
        ws2.append(["Участник","Rest"]+[d["name"] for d in days]+["Лайков найдено","Пропусков по постам"])
        for p in people:
            row=[p["nick"],"Да" if p["rest"] else "Нет"]; likes=misses=0
            for d in days:
                values=con.execute("""SELECT COALESCE(SUM(r.liked),0) l,COALESCE(SUM(r.missed),0) m
                    FROM posts po LEFT JOIN post_results r ON r.post_id=po.id AND r.nick=?
                    WHERE po.day_id=? AND po.status='confirmed'""",(p["nick"],d["id"])).fetchone()
                row.append("REST" if p["rest"] else f'{values["l"]} лайков / {values["m"]} пропусков')
                likes+=values["l"]; misses+=values["m"]
            row.extend([likes if not p["rest"] else "—",misses if not p["rest"] else "—"]); ws2.append(row)
        ws3=wb.create_sheet("Посты и доказательства")
        ws3.append(["День","Автор","Статус","Скриншотов","Участник","Лайк найден","Пропуск","Комментарий","OCR / ручная отметка"])
        rows=con.execute("""SELECT d.name,p.author,p.status,m.nick,m.rest,r.liked,r.missed,r.commented,r.note,
            (SELECT COUNT(*) FROM screenshots s WHERE s.parent_type='post' AND s.parent_id=p.id) shots
            FROM days d JOIN posts p ON p.day_id=d.id JOIN members m ON m.check_id=d.check_id
            LEFT JOIN post_results r ON r.post_id=p.id AND r.nick=m.nick
            WHERE d.check_id=? ORDER BY d.id,p.id,m.nick""",(check_id,)).fetchall()
        for x in rows: ws3.append([x["name"],x["author"],x["status"],x["shots"],x["nick"],x["liked"],x["missed"],x["commented"],x["note"]])
    else:
        ws2=wb.create_sheet("Подписки")
        ws2.append(["Участник","Источник аккаунта","Целевой аккаунт","Приватность","Скриншотов всего","Following: цель найдена?","Followers: цель найдена?","Взаимные","Невзаимные","Статус подтверждения","Статус проверки / заметки"])
        rows=con.execute("""SELECT p.nick,p.source_account,p.target_account,p.target_private,
            (SELECT COUNT(*) FROM screenshots s WHERE s.parent_type IN ('subperson_following','subperson_followers') AND s.parent_id=p.id) shots,
            r.found_following,r.found_followers,r.mutual,r.non_mutual,CASE WHEN r.confirmed=1 THEN 'Подтверждено администратором' ELSE 'ОЖИДАЕТ ПОДТВЕРЖДЕНИЯ' END,r.note
            FROM sub_people p LEFT JOIN sub_results r ON r.person_id=p.id WHERE p.check_id=? ORDER BY p.id""",(check_id,)).fetchall()
        for x in rows: ws2.append(list(x))
    for sheet in wb.worksheets:
        for cell in sheet[1]:
            cell.font=Font(bold=True,color="FFFFFF"); cell.fill=PatternFill("solid",fgColor="252525")
        for col in sheet.columns:
            maxlen=max((len(str(c.value or "")) for c in col),default=10)
            sheet.column_dimensions[get_column_letter(col[0].column)].width=min(max(maxlen+2,12),48)
        for row in sheet.iter_rows():
            for cell in row: cell.alignment=Alignment(vertical="top",wrap_text=True)
    out=BytesIO(); wb.save(out); con.close(); return out.getvalue()
