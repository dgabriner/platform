# Spec: Hide Counterparty sample data

- **Requested by:** Danny   **Owner (builder):** Cursor agent
- **App:** brokerage (Counterparty)
- **Risk tier:** T1   **Date:** 2026-12-24

## Outcome

A signed-in Counterparty member can hide every Sample row with one switch and get a clean live book at once. The rows stay in the database. The same switch shows them again.

## Why now

Live Counterparty is loaded with the sample market (sample listings, members, contacts, rooms, texts and reference prices). The owner asked for an easy switch to a clean slate, for Counterparty only.

## Scope

- In: a per-browser switch on Counterparty pages; hide sample listings, members, contacts, rooms, threads, shares and reference prices from every Counterparty screen and count; keep `flask brokerage clear-samples` as the delete path.
- Out: other apps, deleting sample rows, a site-wide hide that changes what every member sees, a migration.

## Decisions

1. The switch is per browser, stored in the `cp_hide_samples` cookie, like the colour theme. Default is samples shown, so current pages stay the same until someone flips it.
2. Any signed-in Counterparty member can flip it. The header button is on every signed-in page. Account has the same switch with a short note.
3. Hide means the row is gone from lists, counts, search and badges. A direct URL to a hidden sample listing, room, thread, contact or member is 404.
4. Nothing is deleted. Show samples restores the same rows.
5. CLI seed and clear-samples ignore the cookie. They still see every sample row.

## Allowed paths

- `platform_app/apps/brokerage/**`
- `docs/specs/cp9-hide-samples.md`
- `CHANGELOG.md`
- `platform_app/apps/brokerage/README.md`

## Acceptance criteria

1. Given a signed-in member, when they open any Counterparty page, then a Samples switch is in the header.
2. Given sample and real listings, when the member hides samples, then the Market Book, Overview and Intelligence show only real listings and real counts, and a sample deal URL is 404.
3. Given sample contacts, sample members, sample rooms and sample reference prices, when samples are hidden, then those rows leave Network, Messages, Negotiations, The Desk and Intelligence.
4. Given samples are hidden, when the member shows samples again, then the sample rows return.
5. Given samples are shown (the default), existing Counterparty pages and tests keep their current sample labels and counts.
6. The switch needs a signed-in member and a CSRF token. A `next` value that is not a Counterparty path is ignored.

## Test plan

- Unit and page tests in `platform_app/apps/brokerage/tests/test_hide_samples.py`.
- Existing brokerage tests stay unchanged.

## Rollout

- No migration. Live follows `main`. After deploy, sign in and tap Samples in the header.
