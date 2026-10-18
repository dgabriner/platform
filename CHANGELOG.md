# Changelog

## Unreleased

- Run Platform Base on DreamHost shared hosting through FastCGI with SQLite, a private settings file, refusal of placeholder or short secret keys, HTTPS only cookies and invite only sign up (d1-dreamhost-shared).
- Deploy to DreamHost with a server side `update.sh` that pulls one reviewed `main` SHA over HTTPS with a private read only token, backs up, migrates and swaps atomically, since the agent box cannot SSH out (d1-dreamhost-shared).
