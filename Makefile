# Local quality gate. Run `make check` before asking for review.
VENV   ?= /workspace/hello-db/.venv/bin
PY     := $(VENV)/python
# Per-run skip record; check creates it with mktemp and passes it to the sub-make.
SKIPS    ?= /dev/null
# PG_IN_CHECK=0 drops test-pg from check; strict_run.sh runs Postgres once via check-pg instead.
PG_IN_CHECK ?= 1

.PHONY: check check-pg test test-pg lint finite-check binary-size migrations-check secrets lessons smoke backup restore refresh

# STRICT=1 make check fails if any gate was skipped.
check:
	@f=$$(mktemp /tmp/hello-db-skips.XXXXXX); \
	$(MAKE) --no-print-directory -f $(firstword $(MAKEFILE_LIST)) lint finite-check binary-size hooks-test test $(if $(filter 0,$(PG_IN_CHECK)),,test-pg) migrations-check secrets SKIPS=$$f || { rm -f $$f; exit 1; }; \
	if [ -s $$f ]; then \
	  s=$$(paste -sd, $$f); rm -f $$f; \
	  if [ -n "$(STRICT)" ]; then echo "make check: FAILED in STRICT mode, skipped gates: $$s"; exit 1; fi; \
	  echo "make check: passed, but SKIPPED: $$s"; \
	else rm -f $$f; echo "make check: all gates passed (none skipped)"; fi

# One Postgres suite run with the same STRICT skip rule as check:
# STRICT=1 make check-pg fails when .env.postgres is missing.
check-pg:
	@f=$$(mktemp /tmp/hello-db-skips.XXXXXX); \
	$(MAKE) --no-print-directory -f $(firstword $(MAKEFILE_LIST)) test-pg SKIPS=$$f || { rm -f $$f; exit 1; }; \
	if [ -s $$f ]; then \
	  rm -f $$f; \
	  if [ -n "$(STRICT)" ]; then echo "make check-pg: FAILED in STRICT mode, skipped gates: test-pg"; exit 1; fi; \
	  echo "make check-pg: passed, but SKIPPED: test-pg"; \
	else rm -f $$f; echo "make check-pg: Postgres suite passed"; fi

lint:
	$(VENV)/ruff check .

# Fails on a new bare float(), a FloatField/DecimalField without Finite(), or json.loads in apps.
# Known hits live in scripts/finite_baseline.txt (shrink only). Spec: docs/specs/finite-parse.md.
finite-check:
	@$(PY) scripts/check_finite.py

# Fails on a tracked binary over 1 MiB or a docs/ image over 200 KiB.
# Known violators live in scripts/binary_size_baseline.txt (shrink only).
binary-size:
	@$(PY) scripts/check_binary_size.py

test:
	$(VENV)/pytest -q

# Runs only when a real (untracked) Postgres profile exists. The .example file is never used.
test-pg:
	@if [ -f .env.postgres ]; then \
	  echo "pytest on Postgres (.env.postgres)"; ENV_FILE=.env.postgres REQUIRE_DB_ENGINE=postgresql $(VENV)/pytest -q; \
	else echo "SKIP test-pg: no .env.postgres (copy .env.postgres.example and fill it in)"; echo test-pg >> $(SKIPS); fi

# Fresh throwaway SQLite via mktemp (ENV_FILE unset so it can't override onto a real DB):
# upgrade to head, then fail if models drift from migrations. File is removed afterward.
migrations-check:
	@db=$$(mktemp /tmp/hello-db-migrate.XXXXXX.db); \
	  trap 'rm -f "$$db"' EXIT; \
	  n=$$(env -u ENV_FILE DATABASE_URL=sqlite:///$$db $(VENV)/flask --app wsgi db heads 2>/dev/null | grep -c '(head)'); \
	  if [ "$$n" != 1 ]; then echo "FAIL migrations-check: $$n Alembic heads (expected 1). Renumber and re-point down_revision."; exit 1; fi; \
	  env -u ENV_FILE DATABASE_URL=sqlite:///$$db $(VENV)/flask --app wsgi db upgrade; \
	  env -u ENV_FILE DATABASE_URL=sqlite:///$$db $(VENV)/flask --app wsgi db check

secrets:
	@if command -v gitleaks >/dev/null; then gitleaks detect --no-banner --redact; \
	else echo "SKIP secrets: gitleaks not installed"; echo secrets >> $(SKIPS); fi

# Run sample commands through the Cursor shell guard hook (.cursor/hooks/guard-cases.tsv).
.PHONY: hooks-test
hooks-test:
	@$(PY) .cursor/hooks/test_guard.py

# Playwright smoke only (pytest -m e2e). Skips when Playwright or a headless browser is missing,
# so a machine without Chrome stays green. Screenshots: artifacts/smoke/ or $$SMOKE_ARTIFACTS.
smoke:
	$(VENV)/pytest -m e2e

# Click-around demo for Danny. Port 5056+, DB outside the repo. Never touches :5055 or hello.db.
DEMO_DIR  ?= /workspace/demo-data
DEMO_DB   ?= $(DEMO_DIR)/demo.db
DEMO_PORT ?= 5056

.PHONY: demo demo-stop

demo:
	DEMO_DIR=$(DEMO_DIR) DEMO_DB=$(DEMO_DB) DEMO_PORT=$(DEMO_PORT) VENV=$(VENV) ./scripts/demo.sh start

demo-stop:
	DEMO_DIR=$(DEMO_DIR) DEMO_DB=$(DEMO_DB) DEMO_PORT=$(DEMO_PORT) VENV=$(VENV) ./scripts/demo.sh stop

# Pull the free catalog (flask data refresh-sources). Idempotent.
# Live fetch stays off unless CONNECTOR_ALLOW_NETWORK=true. A missing key is a skip.
# One failure does not stop the others.
refresh:
	$(VENV)/flask --app wsgi data refresh-sources

# Index of open lessons in docs/lessons/inbox/ (one file per entry, P0.7). Printed, never committed.
lessons:
	@$(PY) scripts/lessons_index.py

# Consistent copy of DATABASE_URL into backups/. SQLite uses the backup API; Postgres uses pg_dump.
# Stop the app before restore. Drill: docs/backups.md.
backup:
	mkdir -p -m 700 backups
	$(VENV)/flask --app wsgi backup

# Destructive: needs CONFIRM=yes. Refuses on staging and production (use the flask
# command with --allow-env there, after reading docs/backups.md).
restore:
	@test -n "$(FILE)" || { echo "Usage: make restore FILE=backups/hello-db-YYYYMMDDTHHMMSSZ.sqlite CONFIRM=yes"; exit 1; }
	@test "$(CONFIRM)" = yes || { echo "Refusing: make restore replaces the database. Add CONFIRM=yes."; exit 1; }
	$(VENV)/flask --app wsgi restore "$(FILE)" --yes
