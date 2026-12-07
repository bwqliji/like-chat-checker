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
            self.assertEqual(summary["C2"].value,"1 лайков / 0 пропусков")
            self.assertEqual(summary["C3"].value,"REST")
            detail=wb["Посты и доказательства"]
            statuses={detail.cell(row,3).value for row in range(2,detail.max_row+1)}
            self.assertIn("confirmed",statuses); self.assertIn("ocr_done",statuses)

    def test_missing_check_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.sqlite"; con=sqlite3.connect(db); con.execute("CREATE TABLE checks(id INTEGER PRIMARY KEY,kind TEXT,label TEXT,status TEXT,created TEXT)"); con.commit(); con.close()
            with self.assertRaises(ValueError): make_report(str(db),999,"like")

if __name__=="__main__": unittest.main()
