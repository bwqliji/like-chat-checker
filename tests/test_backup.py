import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from backup import create_backup, restore_backup


class BackupTests(unittest.TestCase):
    def test_backup_restores_database_and_uploads(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "data" / "checker.sqlite3"
            uploads = root / "uploads"
            db.parent.mkdir(parents=True)
            uploads.mkdir()
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE sample(value TEXT)")
                con.execute("INSERT INTO sample VALUES('preserved')")
            (uploads / "shot.jpg").write_bytes(b"test screenshot")
            archive = root / "backup.zip"

            create_backup(db, uploads, archive)
            target = root / "restore"
            restore_backup(archive, target)

            with sqlite3.connect(target / "data" / "checker.sqlite3") as con:
                self.assertEqual(con.execute("SELECT value FROM sample").fetchone()[0], "preserved")
            self.assertEqual((target / "uploads" / "shot.jpg").read_bytes(), b"test screenshot")

    def test_restore_refuses_existing_data_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "source.sqlite3"
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE sample(value TEXT)")
            archive = root / "backup.zip"
            create_backup(db, root / "missing_uploads", archive)
            target = root / "restore"
            (target / "uploads").mkdir(parents=True)
            with self.assertRaises(FileExistsError):
                restore_backup(archive, target)

    def test_restore_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../outside.txt", "unsafe")
            with self.assertRaises(ValueError):
                restore_backup(archive, root / "restore")


if __name__ == "__main__":
    unittest.main()
