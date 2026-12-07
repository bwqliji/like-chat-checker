# Backup and restore

The bot stores its SQLite database in `data/checker.sqlite3` and screenshot evidence in `uploads/`. Back up both together.

## Create a ZIP backup

Run from the project folder:

```bash
python backup.py create
```

The archive is created under `backups/` with a timestamp. You can choose paths:

```bash
python backup.py create --db data/checker.sqlite3 --uploads uploads --output matsuo-backup.zip
```

The database is copied using SQLite's online backup API, so a running bot can continue writing while the snapshot is created.

## Restore

Stop the bot first, then:

```bash
python backup.py restore matsuo-backup.zip --target .
```

Restore refuses to overwrite existing database/uploads by default. To overwrite, first save a separate backup and explicitly use `--overwrite`. The restored database is checked with SQLite `PRAGMA integrity_check`.

## Important

- A backup is only useful if it is copied away from the hosting machine (for example to a private cloud drive).
- Do not upload backups containing member lists/screenshots to a public repository.
- Restore into the same folder structure expected by `.env` (`DB_PATH` and `UPLOAD_DIR`).
