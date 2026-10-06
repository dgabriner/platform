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

# Runs only when a Postgres profile exists (P0.1). Skipped otherwise, never silently passed.
test-pg:
	@if [ -f .env.postgres ] || [ -f .env.postgres.example ]; then \
	  f=$$( [ -f .env.postgres ] && echo .env.postgres || echo .env.postgres.example ); \
	  echo "pytest on Postgres ($$f)"; ENV_FILE=$$f $(VENV)/pytest -q; \
	else echo "SKIP test-pg: no Postgres profile on this branch"; fi

# Fresh throwaway SQLite: upgrade to head, then fail if models drift from migrations.
migrations-check:
	@rm -f $(CHECK_DB)
	DATABASE_URL=sqlite:///$(CHECK_DB) $(VENV)/flask --app wsgi db upgrade
	DATABASE_URL=sqlite:///$(CHECK_DB) $(VENV)/flask --app wsgi db check
	@rm -f $(CHECK_DB)

secrets:
	@if command -v gitleaks >/dev/null; then gitleaks detect --no-banner --redact; \
	else echo "SKIP secrets: gitleaks not installed"; fi
