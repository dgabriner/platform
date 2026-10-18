# Watchlists, alerts and the inbox (`platform_app/core/alerts`, `platform_app/core/notify`)

Phase 3 (P3.0). Series are global data (see `docs/data.md`); watchlists, alert rules, alert
events and notifications belong to one workspace and are always read through the current
workspace (`Model.scoped()`, `get_scoped_or_404`). Another workspace's rows answer 404 on
pages and in the API. The evaluator writes inbox rows only. An optional email digest of
unread inbox rows stays off unless `ALERT_EMAIL_DIGEST` is true and an SMTP host, From
and public base URL are set (see Email digest). There is no SMS or webhook.

## Tables (migration `0024_p30_watchlists_alerts`, additive)

| Table | What it holds |
|---|---|
| `watchlists` | Named list per workspace (name unique in the workspace) |
| `watchlist_items` | One series on one watchlist (unique per list) |
| `alert_rules` | One condition on one series: `kind`, `threshold`, `window_days`, `enabled`, `armed`, optional `managed_by` / `managed_ref` |
| `alert_events` | One row per firing, unique per (`rule_id`, `observation_date`) |
| `notifications` | Inbox rows per user and workspace, `read_at` empty while unread |

Deleting a rule deletes its events and their notifications. Deleting a series deletes rules,
events and watchlist items on it.

## Rule kinds

| Kind | Fires when (latest observation `v` on date `d`) |
|---|---|
| `above` | `v >= threshold` |
| `below` | `v <= threshold` |
| `pct_up` | `(v - base) / abs(base) * 100 >= threshold` |
| `pct_down` | `(v - base) / abs(base) * 100 <= -threshold` |

`base` is the last observation on or before `d - window_days`. Percent rules need
`window_days` (1 to 3660) and a positive `threshold` (a percent, e.g. `5`). Without a base
value, or with a base of 0, a percent rule has no answer and the evaluator leaves it alone.
`above` and `below` include the threshold itself (same as the Commodities Tracker flags before
P3.0).

## Thesis signal and task due (migration `0035_subject_alerts_signal`)

Series rules stay on `alert_rules` (`series_id` stays required). Thesis and task rules live
in `subject_alert_rules` and `subject_alert_events` so the series unique key is unchanged.
`wd_theses.signal` is a nullable string (40). Inbox rows gain `notifications.subject_event_id`
(cascade when the subject event is deleted). The API stays series-only. Subject rules are
created on `/alerts/`.

| Kind | Fires when |
|---|---|
| `thesis_signal` | The thesis `signal` text changes after the first evaluation. The first run records `baseline` and does not fire. Later changes write `event_key` `thesis:<id>:<fire_seq>:<old>-><signal>`. A duplicate still advances the baseline. |
| `task_due` | An open task (status not `done`, due date set) is due within `window_days` (0 to 3660). `0` means today or overdue. `event_key` is `task:<id>:<due_date>`, so the same due date fires once. A later due date can fire again. Empty `subject_id` means every open task in the rule's workspace. |

Apps register `CHECKS`, `CHOICES`, `LABELS`, `VERIFIERS`, and an optional `series_url` in
`apps/<name>/alerts.py`. Core collects them from enabled apps and does not import an app.
The worker has no request workspace, so checkers filter by `rule.workspace_id`.

A series alert's inbox URL is the first enabled app that can point that series at one of
its rows (a commodity before a holding before a thesis), otherwise `/alerts/`. Thesis and
task alerts link to the thesis or the project task anchor. The inbox renders `url` as a
link only when it starts with `/`, `http://`, or `https://`.

Pages: members create, pause, resume, test, and delete subject rules on `/alerts/`. Test
runs that one rule. Changing the thesis on a signal rule clears `baseline` and `fire_seq`.
The nightly scheduler enqueues one `evaluate_alerts` job per day
(`dedupe_key` `evaluate_alerts:nightly:<date>` in `DISPLAY_TZ`) so task due dates are
checked even when no series was refreshed. A data refresh still evaluates series rules
and, on that path, subject rules too.

## Evaluator: fire once, dedupe, re-arm

`evaluate_alerts(series_ids=None, *, rule_ids=None, now=None, include_subjects=None)`
(`core/alerts/evaluator.py`) checks each enabled series rule
against its series' latest observation. `include_subjects` defaults to true unless
`rule_ids` is set. Subject counts (`baselined`, `unchanged`, and the shared keys) are
added to the same dict.

* met and armed: record an `alert_events` row for that observation date, add a notification
  for every active member of the rule's workspace, set `armed = False`;
* met and not armed: nothing (it already fired for this episode, counted as `held`);
* not met: set `armed = True` (re-arm), so it fires again the next time the condition holds;
* no data (or a percent rule without a base): nothing changes.

The unique (`rule_id`, `observation_date`) key means a rule never fires twice for the same
observation date, even if it is re-armed in between (a revised value) or two evaluators race
on Postgres (the loser's insert is rolled back and counted as a duplicate). Only that unique
key (`uq_alert_events_rule_id`) counts as "already recorded"; any other database error while
recording (a foreign key, a NOT NULL) fails only that rule: it is rolled back, stays armed
with no event or notification, is logged at error level with its `rule_id`, and the run
continues with the next rule. Each rule commits on its own. The run's counts include `failed`
and `failed_rule_ids`. Other exceptions still abort the run.

When any rule failed, the `evaluate_alerts` job saves the full counts in its `result` and then
fails (the job system has no partial status), so it is queued again with backoff until
`max_attempts` and then marked `failed` (which raises the job failure alert). The job `error`
names the failed rule ids. A retry is safe: rules that already fired are disarmed and deduped,
so only the failed rules can still fire. `flask alerts evaluate` prints the failed count and
exits 1.

Editing a rule on the page or in the API (its series, kind, threshold or window) re-arms
it. Re-arming does not undo history: if an event is already
recorded for the latest observation date, the edited rule does not fire again for that date.
It fires on the next evaluation that sees a newer observation meeting the condition, that is,
when new data arrives.

Managed rules use the same check for create and edit: a new managed rule, and a managed rule
whose series, kind or threshold changes through its app, starts armed only when its condition
does not already hold, so an edit to a value that is already crossed does not fire (see
"Managed rules" below). Rules created on the pages or in the API start armed.

When it runs:

* After a data refresh: `refresh_series()` queues an `evaluate_alerts` job (normal job queue,
  `flask worker` or the in-process scheduler) for the series when the run is `ok`, wrote new or
  changed observations, and at least one enabled rule watches it. Queueing never fails the
  refresh.
* On demand: `flask alerts evaluate` (all enabled rules), `--series-id N` (repeatable) to
  limit it, `--enqueue` to queue the job instead of running in the CLI process.
* `flask seed` (not in production) runs it once after adding the demo data.

New series rules are checked at the next refresh of their series, the nightly job, or the
next `flask alerts evaluate`. Thesis and task rules are checked on those same full runs
and on Test.

## Pages and roles

| Page | Viewer | Member and above |
|---|---|---|
| `/watchlists/`, `/watchlists/<id>` | read | create, rename, delete, add and remove series |
| `/alerts/` (series and subject rules, recent events) | read | create, edit, pause or resume, test, delete |
| `/notifications/` | own inbox, mark read, mark all read | same |

The nav shows Watchlists, Alerts and Inbox with the unread count for the signed-in user in the
current workspace.

## API and token scopes

| Endpoint | Role | Scope |
|---|---|---|
| `GET /api/v1/watchlists`, `GET /api/v1/watchlists/<id>` | viewer | `watchlists:read` |
| `POST /api/v1/watchlists`, `PATCH /api/v1/watchlists/<id>`, `POST .../items`, `DELETE .../items/<series_id>` | member | `watchlists:write` |
| `DELETE /api/v1/watchlists/<id>` | admin | `watchlists:write` |
| `GET /api/v1/alert-rules`, `GET /api/v1/alert-rules/<id>`, `GET /api/v1/alert-events` | viewer | `alerts:read` |
| `POST /api/v1/alert-rules`, `PATCH /api/v1/alert-rules/<id>` | member | `alerts:write` |
| `DELETE /api/v1/alert-rules/<id>` | admin | `alerts:write` |
| `GET /api/v1/notifications`, `GET /api/v1/notifications/unread-count` | viewer | `notifications:read` |
| `POST /api/v1/notifications/<id>/read`, `POST /api/v1/notifications/read-all` | viewer | `notifications:write` |

Delete is admin in the API (the generated-feature ladder) and member on the pages (the app page
pattern). Service accounts have no inbox: their tokens get 403 on `/notifications`.

## Managed rules (Commodities Tracker)

An app with its own threshold columns keeps them mirrored as core rules with
`managed_by = "<app>"` and a unique `managed_ref`. Commodities Tracker does this for
`alert_above` and `alert_below`: one rule per threshold when the commodity has a linked
`series_id` (`managed_ref` `cmd_commodities:<id>:above` or `:below`). Mapper events on
`Commodity` (`apps/commodities/models/commodity.py`) sync the rules in the same transaction on
every write path (pages, API, `/admin`), and delete them with the commodity. A threshold
without a linked series stays in its column only until a series is linked.

A new managed rule (a new commodity, a threshold added, or a series linked later) starts
armed only when the latest value has not already crossed its threshold
(`core.alerts.managed.initial_armed`). A threshold that is already crossed starts disarmed:
no alert on the first evaluation, and an alert once the price clears and crosses again.
Editing a commodity's threshold (or its linked series) applies the same check to the edited
rule, so edits and creates behave the same (P3.2). Changing only the name keeps `armed` as it
is, and `enabled` always stays as the user set it.
Migration `0025_p31_managed_rules_armed` (data only) applied the same rule to managed rules
that 0024 backfilled and that have no events yet; rules with events keep their state.

The commodities page computes its above / below flag from those rules against the latest
value, so it shows the same flags as before, armed or not. Managed rules are read-only on the core pages
and API except `enabled` (the API answers 409); a disabled rule shows no flag and does not
fire. Unwatched commodities keep their rules too, so they can still fire into the inbox.

Expand, migrate, contract: migration 0024 backfilled the rules from the existing columns and
the app still writes both. Later task: stop writing `cmd_commodities.alert_above` /
`alert_below` and drop them in a separate tier 3 migration once nothing reads them.

## Demo data

`flask seed` (not in production) adds "Example markets (fake)" with four fake series and two
example rules: "Example equity up 5% in a week (fake)" (`pct_up` 5 over 7 days on
FAKE-SPY-DEMO, about +7.8% at the end of the synthetic curve, so it fires) and "Example bond
fund below 35 (fake)" (does not fire). It also loads BLS CPI (`CUUR0000SA0`) from
`platform_app/core/data/fixtures/bls/` (shipped with the app, not tests/) through FakeTransport
(no network) and links it onto that watchlist.
With Commodities Tracker enabled, the fake wheat "above 8" rule is already crossed when it is
created, so it starts disarmed and does not fire (its page flag still shows). The evaluator
then runs once, so the dev owner's inbox shows the equity alert. `make demo` and
`scripts/demo_restart_check.sh` assert the watchlist, an unread notification, and the BLS CPI
series with observations.

## Tests

`tests/test_alert_rules.py` (kinds, dedupe, re-arm, refresh job, CLI, seed),
`tests/test_alerts_isolation.py` (pages and API across workspaces),
`tests/test_watchlists_alerts_pages.py`, `tests/test_watchlists_alerts_api.py`,
`tests/test_migration_0024.py` (up, down, up on seeded SQLite) and
`platform_app/apps/commodities/tests/test_core_alert_rules.py` (rule sync, flags unchanged).
P3.1: `tests/test_alert_managed_armed.py` and
`platform_app/apps/commodities/tests/test_managed_rule_armed.py` (no first-evaluation burst),
`tests/test_migration_0025.py` (armed recompute, up, down, up), and
`tests/test_alert_fire_errors.py` (only the unique key is a duplicate; a forced foreign key
failure is counted with the rule still armed; Postgres only: two threads racing on one rule
record exactly one event, and an insert that loses to a committed event is a duplicate).
P3.2: `tests/test_alert_managed_edit_armed.py` and the edit test in
`platform_app/apps/commodities/tests/test_managed_rule_armed.py` (an edit to a crossed value
does not fire), `tests/test_alert_run_continues.py` (a rule with a forced foreign key failure
does not block a second rule in the same run; the job records the counts and retries; the CLI
exits 1).
Subject rules and the optional digest: `tests/test_subject_alerts.py` (baseline, dedupe,
windows, workspace isolation, page create/pause/test, daily enqueue) and
`tests/test_email_digest.py`. `tests/test_migration_0035.py` checks thesis children and an
inbox row survive the SQLite rebuild down and up.

## Email digest

`ALERT_EMAIL_DIGEST` defaults to false. `digest_mode()` is `off`, `unconfigured` (flag on
but host, From, or an http(s) `ALERT_EMAIL_BASE_URL` missing), or `ready`. The nightly job calls `run_email_digest()`. When
the flag is off that returns None, so nightly keeps its existing contributor keys and does not add digest keys. When
ready, unread inbox rows for active users are sent with the stdlib SMTP client (at most
30 lines). Send errors are counted and do not fail the nightly job. `TestingConfig` forces
the flag, host, password, and From off so the suite cannot send mail. Set the flag, host,
and From only in an environment that should send. The password stays in the environment,
never in the message.

Each message has exactly one plain To address; a user email that is a list, has a display
name, or carries a line break is skipped and logged. Links are absolute: the base URL plus
the stored path (a stored absolute http(s) link is kept, anything else is dropped). Times
in the body are in `DISPLAY_TZ`. After a message is handed to SMTP its rows get
`notifications.emailed_at` (migration 0035), so the next nightly run does not resend rows
that are still unread. A failed send leaves `emailed_at` empty so the next run retries.
Task due windows count from today in `DISPLAY_TZ`, not the server's UTC day.
