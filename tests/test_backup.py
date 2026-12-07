import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from backup import create_backup, restore_backup


class BackupTests(unittest.TestCase):
    def make_source(self, root):
        db = root / "data" / "checker.sqlite3"
        uploads = root / "uploads"
        db.parent.mkdir(parents=True, exist_ok=True)
        uploads.mkdir(exist_ok=True)
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE sample(value TEXT)")
            con.execute("INSERT INTO sample VALUES('preserved')")
        (uploads / "shot.jpg").write_bytes(b"test screenshot")
        return db, uploads

    def test_backup_restores_database_and_uploads(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db, uploads = self.make_source(root)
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
            db, uploads = self.make_source(root)
            archive = root / "backup.zip"
            create_backup(db, uploads, archive)
            target = root / "restore"
            (target / "uploads").mkdir(parents=True)
            with self.assertRaises(FileExistsError):
                restore_backup(archive, target)

    def test_restore_rejects_path_traversal_without_writing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../outside.txt", "unsafe")
            target = root / "restore"
            with self.assertRaises(ValueError):
                restore_backup(archive, target)
            self.assertFalse((root / "outside.txt").exists())

    def test_restore_rejects_archive_without_database_before_writing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "missing-db.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("uploads/shot.jpg", "image")
            target = root / "restore"
            with self.assertRaises(ValueError):
                restore_backup(archive, target)
            self.assertFalse((target / "uploads" / "shot.jpg").exists())

    def test_restore_rejects_corrupt_sqlite_before_writing_uploads(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "invalid-db.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("data/checker.sqlite3", "not a database")
                z.writestr("uploads/shot.jpg", "image")
            target = root / "restore"
            with self.assertRaises(sqlite3.DatabaseError):
                restore_backup(archive, target)
            self.assertFalse((target / "uploads" / "shot.jpg").exists())

    def test_restore_rejects_corrupt_zip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "broken.zip"
            archive.write_bytes(b"this is not a zip archive")
            with self.assertRaises(zipfile.BadZipFile):
                restore_backup(archive, root / "restore")


if __name__ == "__main__":
    unittest.main()
