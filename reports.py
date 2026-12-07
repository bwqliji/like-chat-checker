"""Excel report builder for Matsuo Checker."""
import sqlite3
from datetime import datetime
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter


def make_report(db_path, check_id, kind="like"):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    check = con.execute("SELECT id,label,kind,status,created FROM checks WHERE id=?", (check_id,)).fetchone()
    if not check:
        con.close()
        raise ValueError("Проверка не найдена")

    wb = Workbook()
    ws = wb.active
    ws.title = "Сводка"
    ws.append(["MATSUO CHECKER — ПРЕДВАРИТЕЛЬНЫЙ ОТЧЁТ"])
    ws.append(["Проверка", check["label"]])
    ws.append(["Статус", check["status"]])
    ws.append(["Важно", "OCR-результаты предварительные; спорные совпадения требуют ручного подтверждения."])

    if kind == "like":
        confirmed = con.execute("SELECT COUNT(*) FROM posts p JOIN days d ON d.id=p.day_id WHERE d.check_id=? AND p.status='confirmed'", (check_id,)).fetchone()[0]
        pending = con.execute("SELECT COUNT(*) FROM posts p JOIN days d ON d.id=p.day_id WHERE d.check_id=? AND p.status!='confirmed'", (check_id,)).fetchone()[0]
        rest_people = con.execute("SELECT COUNT(DISTINCT member_id) FROM rest_periods WHERE check_id=?", (check_id,)).fetchone()[0]
        rest_count = con.execute("SELECT COUNT(*) FROM rest_periods WHERE check_id=?", (check_id,)).fetchone()[0]
        ws.append(["Постов подтверждено администратором", confirmed])
        ws.append(["Постов ожидают подтверждения", pending])
        ws.append(["Участников с периодами РЕСТА", rest_people])
        ws.append(["Периодов РЕСТА", rest_count])
    else:
        pair_count = con.execute("SELECT COUNT(*) FROM sub_pair_results r JOIN sub_people p ON p.id=r.person_id WHERE p.check_id=?", (check_id,)).fetchone()[0]
        if pair_count:
            confirmed = con.execute("""SELECT COUNT(*) FROM (
                SELECT r.person_id,r.checking_role,MIN(r.confirmed) all_confirmed
                FROM sub_pair_results r JOIN sub_people p ON p.id=r.person_id
                WHERE p.check_id=? GROUP BY r.person_id,r.checking_role HAVING MIN(r.confirmed)=1)""", (check_id,)).fetchone()[0]
            total_accounts = con.execute("SELECT COUNT(*)*2 FROM sub_people WHERE check_id=?", (check_id,)).fetchone()[0]
            ws.append(["Аккаунтов проверено и подтверждено", confirmed])
            ws.append(["Аккаунтов ожидают подтверждения", max(0, total_accounts-confirmed)])
        else:
            confirmed = con.execute("SELECT COUNT(*) FROM sub_results r JOIN sub_people p ON p.id=r.person_id WHERE p.check_id=? AND r.confirmed=1", (check_id,)).fetchone()[0]
            pending = con.execute("SELECT COUNT(*) FROM sub_people p LEFT JOIN sub_results r ON r.person_id=p.id WHERE p.check_id=? AND COALESCE(r.confirmed,0)=0", (check_id,)).fetchone()[0]
            ws.append(["Участников подтверждено администратором", confirmed])
            ws.append(["Участников ожидают подтверждения", pending])

    ws.freeze_panes = "A7"

    if kind == "like":
        people = con.execute("SELECT id,nick,rest FROM members WHERE check_id=? ORDER BY nick", (check_id,)).fetchall()
        days = con.execute("SELECT id,name,date FROM days WHERE check_id=? ORDER BY date,id", (check_id,)).fetchall()
        rest_rows = con.execute("""SELECT m.nick,r.start_date,r.end_date FROM rest_periods r
            JOIN members m ON m.id=r.member_id WHERE r.check_id=? ORDER BY m.nick,r.start_date""", (check_id,)).fetchall()
        ws2 = wb.create_sheet("Участники по дням")
        ws2.append(["Участник", "Периоды РЕСТА"] + [d["name"] for d in days] + ["Лайков найдено", "Пропусков по постам"])
        for person in people:
            own_periods = [r for r in rest_rows if r["nick"] == person["nick"]]
            rest_label = "; ".join(f'{datetime.strptime(r["start_date"], "%Y-%m-%d").strftime("%d.%m.%Y")} — {datetime.strptime(r["end_date"], "%Y-%m-%d").strftime("%d.%m.%Y")}' for r in own_periods)
            if person["rest"]:
                rest_label = (rest_label + "; " if rest_label else "") + "старый статус РЕСТ"
            if not rest_label:
                rest_label = "Нет"
            row = [person["nick"], rest_label]
            likes = misses = 0
            for day in days:
                is_rest = bool(person["rest"]) or any(r["start_date"] <= day["date"] <= r["end_date"] for r in own_periods)
                values = con.execute("""SELECT COALESCE(SUM(r.liked),0) l,COALESCE(SUM(r.missed),0) m
                    FROM posts po LEFT JOIN post_results r ON r.post_id=po.id AND r.nick=?
                    WHERE po.day_id=? AND po.status='confirmed'""", (person["nick"], day["id"])).fetchone()
                if is_rest:
                    row.append("РЕСТ")
                else:
                    row.append(f'{values["l"]} лайков / {values["m"]} пропусков')
                    likes += values["l"]
                    misses += values["m"]
            row.extend([likes if not person["rest"] else "—", misses if not person["rest"] else "—"])
            ws2.append(row)

        ws3 = wb.create_sheet("Посты и доказательства")
        ws3.append(["День", "Дата", "Автор", "Статус", "Скриншотов", "Участник", "Лайк найден", "Пропуск", "Комментарий", "OCR / ручная отметка"])
        rows = con.execute("""SELECT d.name,d.date,p.author,p.status,m.nick,m.rest,r.liked,r.missed,r.commented,r.note,
            (SELECT COUNT(*) FROM screenshots s WHERE s.parent_type='post' AND s.parent_id=p.id) shots
            FROM days d JOIN posts p ON p.day_id=d.id JOIN members m ON m.check_id=d.check_id
            LEFT JOIN post_results r ON r.post_id=p.id AND r.nick=m.nick
            WHERE d.check_id=? ORDER BY d.date,p.id,m.nick""", (check_id,)).fetchall()
        for x in rows:
            own_periods = [r for r in rest_rows if r["nick"] == x["nick"]]
            is_rest = bool(x["rest"]) or any(r["start_date"] <= x["date"] <= r["end_date"] for r in own_periods)
            ws3.append([x["name"], x["date"], x["author"], x["status"], x["shots"], x["nick"],
                "РЕСТ" if is_rest else x["liked"], "РЕСТ" if is_rest else x["missed"],
                x["commented"], "Участник в РЕСТЕ — не учитывается" if is_rest else x["note"]])

        ws_rest = wb.create_sheet("Периоды РЕСТА")
        ws_rest.append(["Участник", "Начало РЕСТА", "Окончание РЕСТА"])
        for r in rest_rows:
            ws_rest.append([r["nick"], datetime.strptime(r["start_date"], "%Y-%m-%d").strftime("%d.%m.%Y"), datetime.strptime(r["end_date"], "%Y-%m-%d").strftime("%d.%m.%Y")])

    else:
        pair_count = con.execute("SELECT COUNT(*) FROM sub_pair_results r JOIN sub_people p ON p.id=r.person_id WHERE p.check_id=?", (check_id,)).fetchone()[0]
        if pair_count:
            ws2 = wb.create_sheet("Подписки по парам")
            ws2.append(["Участник", "Проверяемый аккаунт", "Тип аккаунта", "Ник участника-цели", "Аккаунт для сбора подписок", "Подписка найдена", "Подтверждение", "Примечание"])
            rows = con.execute("""SELECT p.nick,r.checking_account,r.checking_role,tp.nick,r.target_account,r.found,
                CASE WHEN r.confirmed=1 THEN 'Подтверждено администратором' ELSE 'ОЖИДАЕТ ПОДТВЕРЖДЕНИЯ' END,r.note
                FROM sub_pair_results r JOIN sub_people p ON p.id=r.person_id
                JOIN sub_people tp ON tp.id=r.target_person_id
                WHERE p.check_id=? ORDER BY p.id,r.checking_role,tp.id""", (check_id,)).fetchall()
            for x in rows:
                ws2.append(list(x))
        else:
            ws2 = wb.create_sheet("Подписки")
            ws2.append(["Участник", "Источник аккаунта", "Целевой аккаунт", "Приватность", "Скриншотов всего", "Following: цель найдена?", "Followers: цель найдена?", "Взаимные", "Невзаимные", "Статус подтверждения", "Статус проверки / заметки"])
            rows = con.execute("""SELECT p.nick,p.source_account,p.target_account,p.target_private,
                (SELECT COUNT(*) FROM screenshots s WHERE s.parent_type IN ('subperson_following','subperson_followers') AND s.parent_id=p.id) shots,
                r.found_following,r.found_followers,r.mutual,r.non_mutual,
                CASE WHEN r.confirmed=1 THEN 'Подтверждено администратором' ELSE 'ОЖИДАЕТ ПОДТВЕРЖДЕНИЯ' END,r.note
                FROM sub_people p LEFT JOIN sub_results r ON r.person_id=p.id WHERE p.check_id=? ORDER BY p.id""", (check_id,)).fetchall()
            for x in rows:
                ws2.append(list(x))

    for sheet in wb.worksheets:
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="252525")
        for col in sheet.columns:
            maxlen = max((len(str(c.value or "")) for c in col), default=10)
            sheet.column_dimensions[get_column_letter(col[0].column)].width = min(max(maxlen+2, 12), 48)
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)

    out = BytesIO()
    wb.save(out)
    con.close()
    return out.getvalue()
