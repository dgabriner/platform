# Changelog

## Unreleased

- Run Platform Base on DreamHost shared hosting through FastCGI with SQLite, a private settings file, refusal of placeholder or short secret keys, HTTPS only cookies and invite only sign up (d1-dreamhost-shared).
- Deploy to DreamHost with a server side `update.sh` that pulls only the SHA Danny pins in `~/platform-data/deploy-sha` (never the tip of main) from a private GitHub repo over HTTPS with a read only token, backs up, migrates and swaps atomically, latches after any failure until Danny clears it, and rolls back without migrations via `--rollback` only when the database revision is one that release has, since the agent box cannot SSH out (d1-dreamhost-shared).
