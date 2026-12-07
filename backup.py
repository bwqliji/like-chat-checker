"""Create and restore a portable Matsuo Checker backup (SQLite + uploaded evidence)."""
import argparse
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath


DEFAULT_DB = Path("data/checker.sqlite3")
DEFAULT_UPLOADS = Path("uploads")


def create_backup(db_path: Path, uploads: Path, destination: Path) -> Path:
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    snapshot = destination.with_suffix(".sqlite.snapshot")
    try:
        with sqlite3.connect(db_path) as source, sqlite3.connect(snapshot) as target:
            source.backup(target)
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "data/checker.sqlite3")
            if uploads.exists():
                for path in uploads.rglob("*"):
                    if path.is_file():
                        archive.write(path, Path("uploads") / path.relative_to(uploads))
        return destination
    finally:
        snapshot.unlink(missing_ok=True)


def _validate_archive(archive_path: Path, staging: Path) -> Path:
    """Check ZIP paths and CRC, then validate the SQLite backup before touching target."""
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if "data/checker.sqlite3" not in names:
            raise ValueError("Backup archive did not contain data/checker.sqlite3")
        for item in archive.infolist():
            name = PurePosixPath(item.filename)
            if name.is_absolute() or ".." in name.parts or "\\" in item.filename:
                raise ValueError(f"Unsafe archive path: {item.filename}")
        bad_member = archive.testzip()
        if bad_member:
            raise zipfile.BadZipFile(f"Corrupted archive member: {bad_member}")
        archive.extractall(staging)
    staged_db = staging / "data" / "checker.sqlite3"
    if not staged_db.is_file():
        raise ValueError("Backup archive did not contain a valid database file")
    try:
        with sqlite3.connect(staged_db) as con:
            result = con.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        raise sqlite3.DatabaseError("Backup contains an invalid SQLite database") from exc
    if result != "ok":
        raise sqlite3.DatabaseError(f"Backup database failed integrity check: {result}")
    return staged_db


def restore_backup(archive_path: Path, target_dir: Path, overwrite: bool = False) -> None:
    target_dir = target_dir.resolve()
    target_db = target_dir / "data" / "checker.sqlite3"
    target_uploads = target_dir / "uploads"
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup not found: {archive_path}")
    if not overwrite and (target_db.exists() or target_uploads.exists()):
        raise FileExistsError("Target data already exists. Use --overwrite only after making a separate backup.")

    target_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="matsuo-restore-check-", dir=target_dir) as temp:
        staging = Path(temp)
        _validate_archive(archive_path, staging)
        # All archive and DB validation is complete before writing into the target.
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(target_dir)
    with sqlite3.connect(target_db) as con:
        result = con.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise sqlite3.DatabaseError(f"Restored database failed integrity check: {result}")


def main():
    parser = argparse.ArgumentParser(description="Matsuo Checker database and screenshot backup utility")
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("create", help="create ZIP backup")
    make.add_argument("--db", type=Path, default=DEFAULT_DB)
    make.add_argument("--uploads", type=Path, default=DEFAULT_UPLOADS)
    make.add_argument("--output", type=Path, default=Path("backups") / f"matsuo-backup-{datetime.now():%Y%m%d-%H%M%S}.zip")
    restore = sub.add_parser("restore", help="restore backup into a data directory")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--target", type=Path, default=Path("."))
    restore.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.action == "create":
        print(f"Backup created: {create_backup(args.db, args.uploads, args.output)}")
    else:
        restore_backup(args.archive, args.target, args.overwrite)
        print(f"Backup restored to: {args.target.resolve()}")


if __name__ == "__main__":
    main()
