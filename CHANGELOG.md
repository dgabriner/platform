# Changelog

## Unreleased

- Run Platform Base on DreamHost shared hosting through FastCGI with SQLite, a private settings file, refusal of placeholder or short secret keys, HTTPS only cookies and invite only sign up (d1-dreamhost-shared).
- Deploy to DreamHost with a server side `update.sh` that pulls only the SHA Danny pins in `~/platform-data/deploy-sha` (never the tip of main) from a private GitHub repo over HTTPS with a read only token, reads `platform.env` with the same python-dotenv parser as the app, never migrates without a SQLite backup, backs up, migrates and swaps atomically, latches from its first change until full success (so a failed or killed run stops cron until Danny clears it), and rolls back without migrations via `--rollback` only when the database is at that release's head, since the agent box cannot SSH out (d1-dreamhost-shared).
