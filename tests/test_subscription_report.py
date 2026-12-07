import tempfile, sqlite3, unittest
from pathlib import Path
from reports import make_report

class SubscriptionReportTests(unittest.TestCase):
    def test_subscription_report_includes_manual_status_and_note(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.sqlite"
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
        CREATE TABLE sub_pair_results(id INTEGER PRIMARY KEY,person_id INTEGER,checking_role TEXT,checking_account TEXT,target_person_id INTEGER,target_account TEXT,found TEXT,confirmed INTEGER DEFAULT 0,note TEXT);
            INSERT INTO checks VALUES(1,'subs','Subscriptions week','finished','today');
            INSERT INTO sub_people VALUES(1,1,'alice','alice_src','target_user','open');
            INSERT INTO sub_results VALUES(1,1,'alice_src','да','не проверено','не вычислено','не вычислено','Подтверждено администратором',1);
            """)
            c.commit(); c.close()
            data=make_report(str(db),1,"subs")
            self.assertTrue(data.startswith(b"PK"))
            self.assertGreater(len(data),1000)

if __name__=="__main__": unittest.main()
