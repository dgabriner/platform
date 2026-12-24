# Handoff: Anonymous Brokerage to Counterparty

For the Claude Code session that turns the Anonymous Brokerage (`platform_app/apps/brokerage`) into the institutional product **Counterparty**. Written 2026-12-24 from the development sessions of Dec 23 and 24, 2026. Verified against `main` at `9fda532` unless a line says otherwise. Labels: **[verified]** checked in code or on the server at writing time; **[decision]** an owner or design decision (why, not just what); **[history]** what happened and why it matters; **[planned]** not built.

## Startup briefing: read these first, in order

1. `AGENTS.md`: repo rules. They are binding, and some differ from what you would assume: no en or em dashes anywhere, app table prefixes, never weaken a test without a `test-change` label, risk tiers.
2. This file, sections 1 to 6.
3. `docs/specs/ab1-brokerage-prototype.md`: the brokerage contract. Decisions 1 to 21, data model, route table, acceptance criteria, accepted limits.
4. `docs/deploy-dreamhost.md`: the "Follow mode" and "Anonymous Brokerage" sections (how code reaches the live site).
5. `platform_app/apps/brokerage/README.md`: the module map. Then `access.py`, `services.py` and `queries.py`. Those three hold every security and visibility rule; read them before touching any view.
6. `docs/agents/status.md`, `docs/branching.md`, `docs/agents/risk-tiers.md` (governance), and `.cursor/rules/60-data-rules.mdc` (data rules).
7. Specs from parallel work: `docs/specs/ab1-explore-apps.md`, `ab1-showcase-real-data.md`, `ab2-upgrade-plan.md` (a platform upgrade plan written by another session; read it before planning large changes).

## 1. Product vision and owner intent

- **[decision]** Owner: Danny (GitHub `dgabriner`). The brokerage is the front door of platform.sourflour.org. Everything else on the platform is secondary and lives at `/homebase`.
- **[decision] Domain:** energy and environmental commodities: power, renewable PPAs, natural gas, RECs and SRECs, compliance and voluntary carbon, storage and capacity. The reference user is a broker on the renewables and REC desk of a large environmental-commodities brokerage, modeled on Evolution Markets (an Xpansiv company). Seed data mirrors that firm's desks. Do not put real people's names, phones or attributed deals in git. Real users join through invites on the live site.
- **[decision] Roles:** sellers list deal terms (energy type, quantity and unit, start date, term, total contract value, details). Buyers browse by region, size and other filters. Brokers keep a contact list (name plus phone) and share deals. Managers (Manager Mode) bring in prospects with QR codes.
- **[decision] Owner's words:**
  - "ULTRA SIMPLE mobile focused design", and "mimicking texting on an iPhone", "almost real time".
  - "see the market from a glance".
  - "Anonymity on the list is key, but once a deal is moving forward, parties must meet, share legal docs."
- **[decision] Working style:** the owner wants visible progress on the live site quickly and prefers best-judgement decisions over questions ("use your best judgement and keep moving"). Explain risks plainly and briefly. The owner does not use a shell and does not know his platform email login, so plan every operational step around SFTP and the DreamHost panel (section 5).
- **[decision]** Live is a **test site**. It follows `main` automatically, and the owner accepted that.

## 2. How the brokerage evolved (commits and PRs on github.com/dgabriner/platform)

| PR | What | Notes |
|---|---|---|
| #2 | Empty app shell (`flask new-app brokerage`) | Generated tests in `tests/test_pages.py` still pass unchanged; they constrain the layout (section 7). |
| #1 | `update.sh` follow mode (`follow-main` pin) | Included a labeled test-change to two policy guards (`f0ec5f2`). |
| #3 | shellcheck SC2329 fix in `scripts/box_restore.sh` | `main` CI had been red because the runner got a newer shellcheck. |
| #5 | Prototype: foundation, five parallel slices (auth, listings, rooms, contacts, manager), `/brokerage/setup`, the explore-apps branch from another session, migration head tests | Merge `5a0973d`; live 04:00 UTC Dec 24. |
| #10 | Texting (Messages), market at a glance, seed commands, **security review fixes**, plus another session's PRs #6 to #9 (focus ring, nav a11y, hero spacing, upgrade plan) | Merge `9fda532`; live 05:00 UTC. #6 to #9 were closed as "merged through #10". |

**[history] What went wrong and what to copy:**

- **The browser setup page in #5 was critical.** It attached a phone and PIN to the platform owner's existing core account, so a 4 to 6 digit PIN, or any manager's PIN-reset link, could open `/admin` across every workspace. An independent adversarial review agent caught it, and #10 fixed it (decision 13 in the spec). Lesson: run an adversarial security review before every merge that touches identity, and never let a weak credential reach an account that has rights elsewhere.
- **Parallel builders worked well** with this pattern:
  1. One foundation commit with every model, the migration, the shared helpers and a route stub for every endpoint (final URL, endpoint name and decorator).
  2. Builders in separate git worktrees, each owning a disjoint file list, reporting branch and SHA back.
  3. Integration by cherry-picking onto one branch.
  Real conflicts were rare, and the one that mattered was `views/home.py`.
- **Workflow worktrees start at `main`, not your branch.** Builders had to `git merge --ff-only <foundation sha>` first. Tell them to.
- **GitHub cannot apply the `CHANGELOG.md merge=union` rule** in `.gitattributes`, so PR conflict checks flag every concurrent changelog edit. Merge `main` into the branch locally (union applies there), then re-add the blank line between entries.

## 3. Architecture [verified unless marked]

- **Flask modular monolith.** Core is `platform_app/core`; apps live in `platform_app/apps/<name>`, discovered by `core/registry.py`. An app may import core, never another app (`tests/test_boundaries.py`). The brokerage is one blueprint, `brokerage` (prefix `/brokerage`), split across `views/*.py`. The registry imports every module in `views/`, so a new module needs no wiring.
- **Site root.** Core hook: `AppManifest(site_root=True)`. When no enabled app registers `/`, `platform_app/__init__.py` adds `/` with endpoint `site_root` that renders the brokerage home in place (not a redirect, because `tests/test_enabled_apps.py::test_each_app_works_alone` requires 200 at `/`). The core landing page is always at `/homebase` (`core/web.py`, blueprint `homebase`). With all apps enabled, as in tests, the demo app still owns `/`.
- **Own layout.** `templates/brokerage/layout.html` (not core `base.html`): phone first, with a bottom tab bar (Deals, Sell, Messages, Contacts, Manage or Me).
  - Pages add CSS through `{% block head_extra %}` and set `{% block body_class %}`; chat pages hide the chrome.
  - Jinja globals `brk`, `brk_label` and `brk_phone` are registered with `record_once`, so imported macros see them. Context vars: `brk_member`, `brk_unread`. Filters: `brk_money`, `brk_price` (keeps cents), `brk_qty`, plus `brk_when`, `brk_linkify` and others in `messages.py`.
- **Content Security Policy.** `core/observability.py` sets `script-src 'self'` with no unsafe-eval, so there are no inline scripts, no inline handlers and no htmx filter expressions. Behavior lives in `static/brk.js` (copy, confirm, scroll), `static/brk-live.js` (2 s chat polling, 15 s badge, optimistic send with `client_token`, Enter to send), and vendored htmx. Inline styles are allowed.
- **Workspace scoping.** Every `brk_` table is `WorkspaceScoped`. All brokerage rows live in one workspace, slug `brokerage`, and every query filters on `access.workspace_id()`, never on the request's current workspace. Use `access.scoped(Model)`, `access.get_or_404`, and the `queries.*` helpers.
- **Constants and limits** are in `constants.py`: choice lists (energy types, ISO/RTO regions, units, stages), invite caps, lockout numbers, and the upload types (PDF, PNG, JPEG, DOCX; 10 MB, 30 per room) that `uploads.py` checks by magic bytes, never by extension alone.

### Data model (migration `0039_brk_brokerage`; 12 tables, all prefix `brk_`) [verified]

- `Member` (`models/member.py`): `user_id` (unique link to a core User), `phone_e164`, `pin_hash`, `display_name`, `company`, `handle` (4 chars, no 0/O or 1/I), `role` (seller, buyer or broker), `is_manager`, `status`, `failed_pins`, `locked_until`, `hard_locked`, `invited_by_id`, `is_sample`.
- `BrkInvite`: named so to avoid clashing with core `Invite` in SQLAlchemy's registry. `kind` is join or pin_reset; the token is HMAC-derived (section 4).
- `Listing`: public `ref` such as `D-K7F2Q`, plus `is_sample`. `Share` (broker to member, or to a single-use invite).
- `Contact` (owned by a broker, unique per owner and phone, `is_sample`).
- `Room` (one per listing and buyer; `buyer_reveal_at` / `seller_reveal_at`; stages inquiry, negotiating, revealed, contract, closed, declined), `Message`, `RoomRead`, `Document`.
- `Thread` and `ThreadMessage` (direct texts; ordered pair with a CHECK constraint; `client_token` unique per thread for idempotent sends). `MarketRef` (reference prices with source, url, as_of, confidence).

## 4. Identity, authentication and anonymity [verified]

- **Phone members are core Users.** `services.create_member` makes a new User with a random email (`p<random hex>@phone.brokerage.invalid`; never derived from the phone, which closes a core-login timing oracle), a random unusable password, and a `viewer` membership in the brokerage workspace only. Brokerage roles live in `brk_members`.
- **`access.has_core_rights(user)`.** True when the user has any membership outside the brokerage workspace. Such accounts can never sign in with a PIN, and Manager Mode cannot act on them. This is the boundary that stops a PIN from reaching `/admin`. Keep it in any redesign.
- **PIN.** 4 to 6 digits; `access.pin_problem` refuses weak and sequential PINs; hashed with scrypt.
  - Lockout is in the database: 5 wrong in a row means 15 minutes; 10 means a hard lock until a manager unlocks.
  - Wrong PINs are counted with one `UPDATE ... SET failed_pins = failed_pins + 1`, so parallel guesses cannot lose a count.
  - Login answers one generic error with the same status for every failure, and spends a dummy hash check for unknown phones. The core in-process limiter adds a per-IP brake (per process only).
- **Sign-up is invite only** (`AGENTS.md` rule, owner decision). There are two ways in:
  1. Manager QR invites: multi-use up to 500, expiry up to 90 days, preset role or the joiner picks.
  2. Broker share links: single-use, role buyer, land on the shared deal.

  Invites never grant manager.
- **Invite tokens.** The token is the 12-character prefix plus HMAC(SECRET_KEY, prefix). The database stores only the prefix and sha256(token), so a manager can re-show an event QR (`services.invite_token`) while a copy of the database alone cannot rebuild links. Rotating SECRET_KEY makes old QR codes un-showable, but links already handed out keep working. Uses are counted with an atomic UPDATE. Token pages send `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.
- **Manager bootstrap.**
  - `flask brokerage make-manager` prompts for every value. It needs a shell, which the live account does not give us (section 5).
  - `/brokerage/setup`: the platform owner, signed in with the core email login, creates a separate phone-only manager. The owner cannot sign in that way today because nobody knows the platform email login.
  - The live owner manager was created by a one-time server script with a random PIN plus a single-use PIN-reset link that the owner opened himself. Agents must never type or store a user's PIN.
- **Anonymity rules.**
  - Members appear as `Role HANDLE` (for example `Seller K7F2`) via `Member.public_label` and `queries.label_for`. Free text that others see before a reveal (listing details, delivery point, share notes, pre-reveal room messages) is refused when `access.contact_info_in` finds an email, or a phone-like run of 10 or more digits.
  - The reveal is mutual (buyer and seller). After it, names, phones and companies show to the room's parties and documents open. A broker the buyer was invited by is named from the start, and learns the seller only after the reveal; the reveal consent copy names that broker by role (cp4).
  - Managers see identities everywhere.
- **Texting visibility (`queries.py`).**
  - `known_member_ids` (who may text whom) includes contacts in either direction, invites, shares, revealed rooms (pre-reveal rooms only name the broker to the parties), threads that hold at least one text, and managers.
  - `details_member_ids` (who sees another person's company and phone) is narrower: contacts either way, invites, revealed rooms, or the viewer being a manager.
  - Keep "may text" and "may see details" separate.
- **Share results** never single out the listing owner or a paused account. Both get the same stored `Share` row as any member ("Sent in the app", then "Already has this deal", and the "Sent before" mark), but no notification, and the owner never sees a share of their own deal under Shared with me (cp4).
- **Deal room links** show as plain text until both sides reveal; direct threads link as before (cp4).
- **Join** with a phone that is already a member answers the generic `JOIN_REFUSED` (400, counted by the join rate limit), never "has an account" (cp4).

**[decision] Accepted limits** (spec, "Known limits"):
- Phones are not SMS-verified.
- Anyone who knows a member's phone can trigger the lockout.
- The remember cookie lives until the PIN changes.
- A broker who adds a number to Contacts learns whether it is a member.

These are the first things an institutional product must close (section 8).

**[planned] SMS.** No SMS is sent anywhere: outbound sends are off by repo rule (T3) and cost money. Sharing uses `sms:` links that open the broker's own phone. A one-time code at sign-up, Twilio Verify or similar, is the obvious next step and needs owner approval for spend.

## 5. Production deployment [verified Dec 24, 2026]

- **Host.** DreamHost shared hosting, user `platformsf` on `iad1-shared-b7-08.dreamhost.com`. Flask runs under FastCGI (`dispatch.fcgi`, flup) with SQLite at `~/platform-data/platform.db`. Settings are in `~/platform-data/platform.env`, mode exactly 600; `update.sh` and the app refuse any other mode.
- **Deploys.**
  - A panel cron job runs `~/platform-base/deploy/dreamhost/update.sh` every 15 minutes. Before Dec 24 there was no deploy cron at all.
  - `~/platform-data/deploy-sha` contains `follow-main`, so every merge to `main` on `dgabriner/platform` goes live within about 15 minutes.
  - `update.sh` backs up the database to `~/platform-data/backups/` before pip and migrations, unpacks the release with `git archive` into `~/releases/<sha>`, swaps the `~/platform-base` symlink, and logs to `~/platform-data/update.log`.
  - A failed run writes `update.failed`, which blocks every later deploy until someone reads the log and deletes it.
  - To freeze the site, write a full SHA into the pin.
- **Settings added Dec 24.** `ENABLED_APPS` has `brokerage` appended. The other apps listed there are commodities, meals, opportunities, portfolio, projects, realestate and worlddata; demo and land are off. `BROKERAGE_UPLOAD_DIR=~/platform-data/brokerage-uploads` (folder mode 700; not covered by the database backup). `BROKERAGE_PUBLIC_URL=https://platform.sourflour.org` (pins the host in QR codes and texted links).
- **Agent access.**
  - SFTP with an SSH key that is authorized from the owner's workstation. Remote shell commands authenticate but silently do not run (cause unknown, so don't sink time into it).
  - The DreamHost panel, through the owner's browser session. Panel pages under `users.*` redirect to the website list; cron jobs live at `index.cgi?tree=advanced.cron`.
- **Running a one-off server command with no shell.** This pattern worked:
  1. Upload a script to `~/platform-data/` with mode 600. Make it idempotent with a done-file, and have it exit quietly until the code it needs is deployed.
  2. Add a panel cron job for user `platformsf` running every 10 minutes: `cd /home/platformsf/platform-base && ENV_FILE=/home/platformsf/platform-data/platform.env /home/platformsf/venv-platform/bin/python <script> >> <log> 2>&1`.
  3. Read the result over SFTP, then delete the cron job and the script.
- **Editing `platform.env`.** Download it without ever printing it (it holds SECRET_KEY), edit, upload under a temporary name, `chmod 600`, then `rename` over the original. The file uses CRLF line endings; keep them.
- **Live data now.** One real member exists (the owner, a manager, role broker). The sample market is also loaded, all `is_sample`:
  - 27 reference prices, 46 listings, 10 rooms;
  - 13 sample members, including 3 sample brokers;
  - text threads and contacts on the owner's account.

  `flask brokerage clear-samples --yes` removes them and keeps any room a real buyer or seller is in.
- **Live, not production.** CSRF and secure cookies are on. The core `/health` and `/version` endpoints exist. `post_deploy_check.py` and the host-lock tooling were built by earlier agents on a Linux box that this team does not have.

## 6. Governance, agents and parallel work

- **Rules (AGENTS.md, docs/branching.md).**
  - One task, one branch.
  - A spec in `docs/specs/` with acceptance criteria.
  - Every PR description carries the risk tier (T0 to T4), evidence and a 3-line retro.
  - No commits to `main`.
  - Never change an existing test's expected values without stopping, explaining, and labeling the commit `test-change` (T2). The owner approved such changes when the behavior changed on purpose.
  - Additive migrations, with numbers reserved in `docs/migrations-reserved.md` (0040 to 0046 belong to other lanes, 0047 is `brk_negotiations`, next free is 0048).
  - Adding a dependency is T2 and needs a stated reason; `segno` was added for QR codes.
  - Deploy is T3. Spending money, deleting real data or backups, rotating credentials and force-pushing are T4.
- **[history] Merging in practice.** The original flow (Reviewer pass file, `scripts/merge_reviewed.sh`) belongs to an older multi-agent Linux setup. The owner merged through GitHub PRs and said: "use your best judgement and keep moving". In practice: open a PR, wait for green CI (about 30 minutes, SQLite plus Postgres on GitHub Actions), then merge with a merge commit. Because merging means deploying, never merge red. Auto-fix on PRs wakes the session on CI failures and conflicts.
- **Agent organization.** Several tools work in this repo at once:
  - this Claude Code line of sessions;
  - another Claude Code session, which made `ab1-explore-apps` and the four small UI PRs #6 to #9;
  - a Cursor agent, which made PR #4 (the copper header);
  - possibly Grok Build.

  The owner's main checkout at `C:\Users\918825809\platform` is often on another agent's branch; at writing time `ab1-explore-apps` was checked out, holding commits that are already in `main`. Work in your own git worktree. Never switch, reset or edit files in someone else's checkout. Land everything through PRs.
- **[decision]** Danny agreed that other agents stay off the brokerage home, market and messages files while a round that owns them is open. Re-agree file ownership at the start of Counterparty.
- **State at writing time.** No open PRs. Remote branches `ab0-*`, `ab1-brokerage-prototype`, `ab2-*` and `cursor/add-site-color-447d` are all merged and safe to delete if the owner agrees.

## 7. Development environment and tests [verified on the owner's Windows PC]

- **Python and venv.** Python 3.14 (CI uses 3.13), venv at `C:\Users\918825809\platform\.venv`. Git Bash and PowerShell are available. There is no make, Postgres, gitleaks, Docker or WSL, so `make check` and `STRICT=1 make check` cannot run here. Use CI as the Postgres and STRICT gate.
- **Windows workaround.** `conftest.py` imports `fcntl` at session end, which crashes pytest on Windows. Put a stub `fcntl.py` (`LOCK_EX`, `LOCK_NB`, `LOCK_UN`, and a no-op `flock`) in a folder outside the repo and set `PYTHONPATH` to it.
- **Known Windows-only failures** (they pass on Linux): `test_boundaries::test_cross_app_imports_are_flagged` and `test_registry::test_demo_app_discovered` (backslash paths); the dreamhost, host_lock, post_deploy, box_restore and hardening tests (POSIX modes, `pwd`, `flock`); and `/version` tests (`os.O_NONBLOCK`).
- **Commands:**
  - Brokerage suite: `PYTHONPATH=<shim> .venv/Scripts/pytest -q -p no:cacheprovider platform_app/apps/brokerage --junitxml=<tmp>.xml`. 836 tests at `9fda532`, about 10 minutes. The summary line is often missing on Windows, so read counts from the junit XML.
  - Gates: `.venv/Scripts/ruff check .` and `.venv/Scripts/python scripts/check_finite.py`. The second refuses bare `float()` in app code; use `core.numbers.parse_finite`. Also check that changed files contain no U+2013 or U+2014.
  - Migrations: run against a throwaway `DATABASE_URL=sqlite:///<tmp>`: `flask --app wsgi db upgrade`, then `db check` (expects "No new upgrade operations detected"), then downgrade to `0038_wd_feed_demo` and upgrade again. Autogenerate with `db migrate --rev-id 0040_brk_<name>`, and watch the naming convention for a doubled check-constraint prefix (as with `ck_brk_threads_ordered_pair`).
- **Test fixtures.** The `brk` fixture (`tests/conftest.py`) creates members (fictional 555-01xx phones, PIN `2468`, test password so core `/login` works), listings, rooms, messages and invites. Sign in with `brk.login(client, member)`. In tests, CSRF is off.
- **Tests that constrain design** (do not break them silently):
  - `tests/test_pages.py` (generated) and `tests/test_enabled_apps.py::test_each_app_works_alone[brokerage]`: `/brokerage/` and `/` must answer 200, carry `class="brand" href="/brokerage/"` with `data-app="brokerage"`, and redirect signed-out users to a URL containing `/login`.
  - `tests/test_search_core.py` pins the exact set of search sources (the brokerage has none).
  - `tests/test_migration_0024.py` and `test_migration_0038.py` pin the current head; every new migration updates them (a labeled test-change, which is the established convention).
  - `tests/test_dreamhost_entry.py` asserts exact sentences in `docs/deploy-dreamhost.md`.

## 8. Known defects, gaps and risks (verify before relying on any)

- **[verified] Security limits** (spec "Known limits"): unverified phones; lockout can be triggered by anyone who knows a phone; long-lived remember cookie; contact-based membership discovery. One handle per member links all of that member's listings, so one reveal unmasks every past and future deal (a per-listing or per-room pseudonym would fix it).
- **[verified] SQLite on shared hosting.** One writer at a time. Chat polling every 2 s per open chat goes through FastCGI; fine for a pilot, not for institutional load. Uploads are outside the database backup.
- **[verified] No in-app notifications for direct texts** (owner decision); the core notifications inbox is never shown in the brokerage UI.
- **[verified] Data rules.** `seed-market` / `clear-samples` use an app-specific `is_sample` label instead of the core `example` convention and `make demo` (deliberate, spec decision 20). The data rules also want `CONFIRM=yes` on destructive commands; `clear-samples` uses `--yes`.
- **[verified] `message_to` is a GET that creates an empty thread.** That is harmless now that empty threads make nobody known, but a POST would be cleaner.
- **[verified] Unit mixing.** Listing quantities mix units (MWh, MW, MMBtu, REC, tCO2e). Market totals and price bands are per unit, and capacity prices sit in the `price` field with their basis explained in the details text. There is no unit normalization.
- **[unknown] Server shell.** Why SSH command execution returns nothing for `platformsf`; panel cron works.
- **[history] Ignore** the `.claude/worktrees/*` folders and `worktree-*` branches in the owner's checkout: leftovers of builder agents.

## 9. Opportunities for Counterparty (ideas, not decisions)

Identity and trust:
- Verified identity: SMS one-time code at sign-up, then KYC/KYB.
- Firm accounts (company entity, desk members, permissions).
- Counterparty credit limits and approvals.
- NDA or click-through before seeing full terms.
- Audit log of reveals, document access and stage changes.

Trading workflow:
- Buy-side RFQs (requests) as well as offers.
- Bids and offers with expiry; indicative versus firm pricing.
- Per-deal pseudonyms instead of a member-wide handle.
- Saved searches and alerts.
- Unit normalization (MWh equivalents, $/kW-month).
- Contract documents with e-signature (an outside service: T3, and it spends money).

Platform:
- Postgres instead of SQLite for concurrency (the core already supports and tests it).
- Server push (SSE or WebSocket) instead of polling, which needs hosting beyond shared FastCGI.
- Web push notifications.
- A real admin console for compliance.
- Data retention and export.

## 10. Sensitive items deliberately left out

There are no credentials, PINs, tokens, phone numbers or SSH key details here. The owner's account and PIN exist on the live server only. The GitHub repo is **public**, so treat every committed byte as published.
