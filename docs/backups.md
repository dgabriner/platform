# Backups and the restore drill

`make backup` writes a consistent copy of `DATABASE_URL` into `backups/` (gitignored).

| Engine | Command behind the make target | File |
|---|---|---|
| SQLite file | Python `sqlite3` backup API | `backups/hello-db-YYYYMMDDTHHMMSSZ.sqlite` |
| Postgres | `pg_dump --format=custom --no-owner --no-acl` | `backups/hello-db-YYYYMMDDTHHMMSSZ.dump` |

An in-memory SQLite URL is refused. The database password is not put in the file name and is not written to the app log. `pg_dump` still receives the URL on its command line, which a process listing on that machine can see. Run the command on a machine you trust.

`make restore FILE=backups/<file> CONFIRM=yes` replaces the configured database. It refuses to run without the file or without `CONFIRM=yes`. The flask command is `flask --app wsgi restore PATH --yes`. Without `--yes` it stops. On staging or production (`APP_ENV`) it also refuses unless you add `--allow-env staging` (or `production`), naming the environment you mean; `make restore` never passes that flag.

`BACKUP_DIR`, when set, replaces `backups/` as the default folder (DreamHost: `~/platform-data/backups`). `flask backup --prefix nightly` names the file `nightly-<utc stamp>.sqlite` (or `.dump`), and `--keep N` (N at least 1) then deletes all but the newest N files in that folder whose names are exactly `nightly-YYYYMMDDTHHMMSSZ.sqlite` or `.dump` with ASCII digits. The file just written always stays and counts as the newest of the N, even if another name sorts after it (a file stamped in the future), so `--keep 1` never deletes the new backup. Nothing else there is ever pruned: not `hello-db-*`, not `update.sh` copies, not symlinks or `.partial` files, not names with other digits. `--keep` needs `--prefix nightly` and refuses `--dest`, so it only ever prunes in `BACKUP_DIR` (or `backups/`), never in a folder named by hand. Missing folders on the way to the backup folder are created mode 700 too, whatever the umask.

Backup files are written mode 600 in a mode 700 `backups/` directory, including the `.partial` file while a backup is being written. On Postgres the password is taken out of the URL and handed to `pg_dump` and `pg_restore` in `PGPASSWORD`, so it never appears on the command line or in `ps`.

Stop the app before a restore. On SQLite the restore replaces the file. On Postgres `pg_restore --clean --if-exists` drops and recreates objects in that database. Take a fresh backup first if the current data might still be needed.

Render's own database exports are a separate path. They are described in `docs/deploy.md`. This command is for a database you run yourself (SQLite on a free host, Postgres on a VM, or the dev database on the box).

## Restore drill

Do this once on a copy, and again after any change to the backup command. Use a scratch database, not the only copy of real data.

1. Note a row you can recognize (your user email, or a greeting).
2. `make backup`. Write down the path it prints.
3. Copy that file somewhere else (another disk, or download it from the host). A backup that lives only next to the database is not a backup.
4. Stop the app (the dev server, gunicorn, or the PythonAnywhere web app reload after the restore, not during it).
5. Optional damage, so the restore has something to undo: rename the SQLite file, or insert a junk row.
6. `make restore FILE=backups/hello-db-<stamp>.sqlite CONFIRM=yes` (or the `.dump` file on Postgres).
7. Start the app. Open `/health` and expect HTTP 200. Open `/status` and expect "The database is reachable."
8. Sign in and confirm the row from step 1 is back.
9. If the restore was a drill on the real file and something looks wrong, stop the app and restore the copy from step 3 the same way.

Postgres on a server you administer:

```bash
# backup (custom format)
pg_dump --format=custom --no-owner --no-acl --file=backups/hello-db-drill.dump "$DATABASE_URL"
# restore into a scratch database you created for the drill
pg_restore --clean --if-exists --no-owner --no-acl --dbname="$SCRATCH_DATABASE_URL" backups/hello-db-drill.dump
```

`make backup` and `make restore` call those same flags. `DATABASE_URL` may use the `postgresql+psycopg://` prefix; the command strips `+psycopg` and moves the password into `PGPASSWORD` before it calls `pg_dump`.

SQLite on the box, without make:

```bash
flask --app wsgi backup
flask --app wsgi restore backups/hello-db-YYYYMMDDTHHMMSSZ.sqlite --yes
```
