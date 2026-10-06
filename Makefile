# Local quality gate. Run `make check` before asking for review.
VENV   ?= /workspace/hello-db/.venv/bin
PY     := $(VENV)/python
CHECK_DB := /tmp/hello-db-check-$(shell id -u).db

.PHONY: check test test-pg lint migrations-check secrets

check: lint test test-pg migrations-check secrets
	@echo "make check: all gates passed"

lint:
	$(VENV)/ruff check .

test:
	$(VENV)/pytest -q

# Runs only when a real (untracked) Postgres profile exists. The .example file is never used.
test-pg:
	@if [ -f .env.postgres ]; then \
	  echo "pytest on Postgres (.env.postgres)"; ENV_FILE=.env.postgres REQUIRE_DB_ENGINE=postgresql $(VENV)/pytest -q; \
	else echo "SKIP test-pg: no .env.postgres (copy .env.postgres.example and fill it in)"; fi

# Fresh throwaway SQLite (ENV_FILE unset so it can't override onto a real DB): upgrade to head, then fail if models drift from migrations.
migrations-check:
	@n=$$(env -u ENV_FILE DATABASE_URL=sqlite:///$(CHECK_DB) $(VENV)/flask --app wsgi db heads 2>/dev/null | grep -c '(head)'); \
	  if [ "$$n" != 1 ]; then echo "FAIL migrations-check: $$n Alembic heads (expected 1). Renumber and re-point down_revision."; exit 1; fi
	@rm -f $(CHECK_DB)
	env -u ENV_FILE DATABASE_URL=sqlite:///$(CHECK_DB) $(VENV)/flask --app wsgi db upgrade
	env -u ENV_FILE DATABASE_URL=sqlite:///$(CHECK_DB) $(VENV)/flask --app wsgi db check
	@rm -f $(CHECK_DB)

secrets:
	@if command -v gitleaks >/dev/null; then gitleaks detect --no-banner --redact; \
	else echo "SKIP secrets: gitleaks not installed"; fi
