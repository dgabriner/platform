# Review rules (platform repo)

Used by Platform Reviewer and by Bugbot if it is ever turned on. Paths assume the `platform_app/core` + `platform_app/apps/<name>` layout.

Flag as blocking:
1. A model change without a matching Alembic migration, or a migration without a working `downgrade()`.
2. A destructive migration (drop, rename, type change) in the same change as the code that depends on it.
3. Any import from `platform_app/apps/<x>` inside `platform_app/apps/<y>`.
4. A new query on an app table that does not filter by `workspace_id` (once workspaces exist).
5. A route or API endpoint without a role or membership check.
6. Secrets, tokens, `.env` content (other than `*.example`), databases, or real personal data in the diff.
7. Tests that call the network, or edits that weaken, skip, or delete existing assertions without a `test-change` mark and reason.
8. Production code that special-cases test inputs or detects the test environment to change behavior.
9. Fetched or user content rendered with `|safe` or passed to an LLM as instructions.
10. A connector without declared rate limits, cache TTL, budget, and fixtures.
11. A `make check` claim with no pasted output, or a SKIP hidden as a pass.

Flag as non-blocking:
- Changes over about 300 changed lines (excluding generated files) or mixing refactor and behavior change.
- Duplicated logic that already exists in `core/` or a generator template.
- Missing risk tier, evidence, or retro lines in the review post.
- En dashes or em dashes in docs or commit messages.
