import tempfile, sqlite3, unittest
from pathlib import Path
from io import BytesIO
from openpyxl import load_workbook
from reports import make_report

class ReportTests(unittest.TestCase):
    def make_like_db(self, db):
        c=sqlite3.connect(db)
        c.executescript("""
        CREATE TABLE checks(id INTEGER PRIMARY KEY,kind TEXT,label TEXT,status TEXT,created TEXT);
        CREATE TABLE members(id INTEGER PRIMARY KEY,check_id INTEGER,nick TEXT,rest INTEGER);
        CREATE TABLE days(id INTEGER PRIMARY KEY,check_id INTEGER,name TEXT,date TEXT,status TEXT);
        CREATE TABLE posts(id INTEGER PRIMARY KEY,day_id INTEGER,author TEXT,status TEXT);
        CREATE TABLE post_results(id INTEGER PRIMARY KEY,post_id INTEGER,nick TEXT,liked INTEGER,commented INTEGER,missed INTEGER,note TEXT);
        CREATE TABLE screenshots(id INTEGER PRIMARY KEY,parent_type TEXT,parent_id INTEGER,file_id TEXT,path TEXT,created TEXT);
        CREATE TABLE sub_people(id INTEGER PRIMARY KEY,check_id INTEGER,nick TEXT,source_account TEXT,target_account TEXT,target_private TEXT);
        CREATE TABLE sub_results(id INTEGER PRIMARY KEY,person_id INTEGER,account TEXT,found_following TEXT,found_followers TEXT,mutual TEXT,non_mutual TEXT,note TEXT,confirmed INTEGER DEFAULT 0);
        CREATE TABLE rest_periods(id INTEGER PRIMARY KEY,check_id INTEGER,member_id INTEGER,start_date TEXT,end_date TEXT,created TEXT);
        CREATE TABLE sub_pair_results(id INTEGER PRIMARY KEY,person_id INTEGER,checking_role TEXT,checking_account TEXT,target_person_id INTEGER,target_account TEXT,found TEXT,confirmed INTEGER DEFAULT 0,note TEXT);
        INSERT INTO checks VALUES(1,'like','Week 1','finished','today');
        INSERT INTO members VALUES(1,1,'alice',0),(2,1,'bob',1);
        INSERT INTO days VALUES(1,1,'Monday','2026-12-07','finished');
        INSERT INTO posts VALUES(1,1,'author confirmed','confirmed'),(2,1,'author pending','ocr_done');
        INSERT INTO post_results VALUES(1,1,'alice',1,0,0,'admin confirmed');
        INSERT INTO post_results VALUES(2,1,'bob',0,0,0,'Rest');
        INSERT INTO post_results VALUES(3,2,'alice',1,0,0,'OCR pending');
        INSERT INTO post_results VALUES(4,2,'bob',0,0,0,'Rest');
        """)
        c.commit(); c.close()

    def test_like_report_contains_sheets_rest_and_only_confirmed_totals(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.sqlite"; self.make_like_db(db)
            data=make_report(str(db),1,"like")
            self.assertTrue(data.startswith(b"PK")); self.assertGreater(len(data),1000)
            wb=load_workbook(BytesIO(data),data_only=True)
            summary=wb["Участники по дням"]
            self.assertEqual(wb["Сводка"]["A5"].value,"Постов подтверждено администратором")
            self.assertEqual(wb["Сводка"]["B5"].value,1)
            self.assertEqual(wb["Сводка"]["A6"].value,"Постов ожидают подтверждения")
            self.assertEqual(wb["Сводка"]["B6"].value,1)
            self.assertEqual(summary["C2"].value,"1 лайков / 0 пропусков")
            self.assertEqual(summary["C3"].value,"REST")
            detail=wb["Посты и доказательства"]
            statuses={detail.cell(row,3).value for row in range(2,detail.max_row+1)}
            self.assertIn("confirmed",statuses); self.assertIn("ocr_done",statuses)

    def test_subscription_report_marks_unconfirmed_and_confirmed_rows(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.sqlite"; self.make_like_db(db)
            con=sqlite3.connect(db)
            con.execute("INSERT INTO checks VALUES(2,'subs','Subscriptions week','finished','today')")
            con.execute("INSERT INTO sub_people VALUES(1,2,'Lika','source_a','target_a','closed')")
            con.execute("INSERT INTO sub_people VALUES(2,2,'Matsuo','source_b','target_b','open')")
            con.execute("INSERT INTO sub_results VALUES(1,1,'source_a','да','нет','нет','да','OCR needs review',0)")
            con.execute("INSERT INTO sub_results VALUES(2,2,'source_b','да','да','да','нет','Admin confirmed',1)")
            con.executemany("INSERT INTO sub_pair_results(person_id,checking_role,checking_account,target_person_id,target_account,found,confirmed,note) VALUES(?,?,?,?,?,?,?,?)",[
                (1,"source","source_a",2,"target_b","да",1,"checked"),
                (1,"target","target_a",2,"target_b","да",1,"checked"),
                (2,"source","source_b",1,"target_a","нет",0,"pending"),
                (2,"target","target_b",1,"target_a","нет",0,"pending")])
            con.commit(); con.close()
            data=make_report(str(db),2,"subs")
            wb=load_workbook(BytesIO(data),data_only=True)
            sheet=wb["Подписки"]
            self.assertEqual(wb["Сводка"]["A5"].value,"Участников подтверждено администратором")
            self.assertEqual(wb["Сводка"]["B5"].value,2)
            self.assertEqual(wb["Сводка"]["A6"].value,"Аккаунтов ожидают подтверждения")
            self.assertEqual(wb["Сводка"]["B6"].value,2)
            self.assertEqual(sheet["J2"].value,"ОЖИДАЕТ ПОДТВЕРЖДЕНИЯ")
            self.assertEqual(sheet["J3"].value,"Подтверждено администратором")
            pairs=wb["Подписки по парам"]
            self.assertEqual(pairs["B2"].value,"source_a")
            self.assertEqual(pairs["E2"].value,"да")

    def test_rest_periods_are_shown_and_excluded_from_day_totals(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.sqlite"; self.make_like_db(db)
            con=sqlite3.connect(db)
            con.execute("INSERT INTO rest_periods(check_id,member_id,start_date,end_date,created) VALUES(1,1,'2026-12-07','2026-12-07','today')")
            con.commit(); con.close()
            data=make_report(str(db),1,"like")
            wb=load_workbook(BytesIO(data),data_only=True)
            summary=wb["Участники по дням"]
            self.assertEqual(summary["C2"].value,"РЕСТ")
            self.assertEqual(summary["E2"].value,0)
            self.assertEqual(wb["Периоды РЕСТА"]["A2"].value,"alice")
            self.assertEqual(wb["Периоды РЕСТА"]["B2"].value,"2026-12-07")

    def test_missing_check_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.sqlite"; con=sqlite3.connect(db); con.execute("CREATE TABLE checks(id INTEGER PRIMARY KEY,kind TEXT,label TEXT,status TEXT,created TEXT)"); con.commit(); con.close()
            with self.assertRaises(ValueError): make_report(str(db),999,"like")

if __name__=="__main__": unittest.main()
