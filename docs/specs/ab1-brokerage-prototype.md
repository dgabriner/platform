# Spec: Anonymous Brokerage prototype (ab1-brokerage-prototype)

- **Requested by:** Danny   **Owner (builder):** Claude Code
- **App:** brokerage (plus two small core hooks)
- **Risk tier:** T2 (new auth path, new dependency `segno`, migration 0039, file uploads)   **Date:** 2026-12-23

## Outcome

platform.sourflour.org opens on the Anonymous Brokerage, a phone-first site where sellers list energy deals, buyers browse them anonymously, brokers keep a contact list and share deals, and interested parties talk in a deal room that stays anonymous until both sides agree to reveal who they are. After the reveal they share legal documents and move the deal to contract. Danny (Manager Mode) brings in prospects with a QR code that opens a sign-up page. Everything else that lived at `/` moves to `/homebase`.

## Decisions (made here; change them in a later spec if Danny disagrees)

1. **Sign-up needs a manager or broker invite.** The AGENTS.md rule says sign-up is invite only, so the "phone number plus PIN" sign-up is the page a QR code or share link opens. There is no open sign-up page. An event QR can allow many uses (default 25, at most 500) and expires (default 7 days, at most 90). An invite never grants Manager.
2. **Phone numbers are not verified by SMS.** Sending SMS costs money and is an outside send (T3), so trust comes from the invite. A later spec can add a one-time code.
3. **PINs are 4 to 6 digits,** hashed like passwords (scrypt). Obvious PINs (all one digit, straight runs like 1234 or 4321, 0000) are refused at sign-up. Lockout lives in the database so it holds across server processes: 5 wrong PINs in a row lock the account for 15 minutes; 10 in a row lock it until a manager unlocks it. The login error never says whether the phone exists.
4. **Phone users are core users.** Each brokerage member is a core `User` (synthetic email `p<digits>@phone.brokerage.invalid`, random unusable password) with a `viewer` membership in one dedicated workspace (slug `brokerage`). Brokerage roles live in `brk_members`. Every brokerage query filters on that workspace id.
5. **One role per member:** seller, buyer or broker, plus an `is_manager` flag. A manager can change a member's role.
6. **Anonymity:** every member has a random public handle (`K7F2`). Listings and deal rooms show "Seller K7F2" or "Buyer 9QXA", never a name, phone or company. Listing details and pre-reveal messages that contain a phone number or email address are refused with a clear message. Managers see real identities (they run the brokerage).
7. **Reveal is mutual.** In a deal room the buyer and the seller each tap "Agree to reveal". When both have agreed, the room shows both names, phones and companies to the room's parties, and documents can be shared. A broker who brought the buyer is shown to both sides by name from the start (the buyer already knows their broker).
8. **Documents:** PDF, PNG, JPEG or DOCX, at most 10 MB, checked by content, stored outside the web root under `BROKERAGE_UPLOAD_DIR` with random names, served only to the room's parties and managers as a download. With `BROKERAGE_UPLOAD_DIR` unset, uploads are switched off and the room says so (DreamHost releases are replaced on every deploy, so a folder inside the release would lose files).
9. **Root page:** a new optional manifest flag `site_root=True` makes `/` redirect to that app's home when no enabled app serves `/` itself (on the live site no app does). The core landing page is also served at `/homebase` in every configuration. With all apps enabled the demo app still owns `/`, so existing tests are unchanged.
10. **No outside sends.** Sharing with a contact who is not a member makes a single-use invite and an `sms:` link the broker taps to send from their own phone. Members get an in-app notification (core `notifications`, kind `brokerage`).
11. **QR codes** are inline SVG made by `segno` (pure Python, no dependencies, BSD license). Reason for the new dependency: a QR code is the one thing the page cannot do with the vendored scripts, and the page security policy forbids inline scripts.
12. **Manager bootstrap:** `flask brokerage make-manager` prompts for phone, name and PIN (the PIN hidden), so no number or PIN is ever in git, the shell history or a log.

## Decisions after the security review (round two)

13. **Manager setup makes a separate account.** `/brokerage/setup` (platform owner only) creates a new phone-only manager; it never attaches a phone or PIN to the owner's platform account. PIN sign-in and every Manager Mode action refuse any account that has rights outside the brokerage workspace, so a PIN can never open /admin.
14. **Wrong PINs are counted in the database in one statement**, so parallel guesses cannot slip past the lockout.
15. **Core users of members get a random email** (not derived from the phone), so core /login and the token endpoint say nothing about which phones are members.
16. **Only the inviting broker is attached to a buyer's deal rooms**, and only for a deal that broker shared with them. A room's broker learns the seller only after the reveal.
17. **Texting shows company and phone only to people who already know them** (in my contacts or I am in theirs, an invite between us, a revealed deal room, or a manager looking); otherwise a name only. Empty threads make nobody known.
18. **Share results never single out the listing owner or a paused account** (they read "Sent in the app"), and share links carry no contact name. Managers never see brokers' share links.
19. **Deal rooms:** at most 30 messages a minute per member and 30 documents per room.
20. **Sample data:** `seed-market` and `clear-samples` use the app's own Sample label instead of the core example convention and `make demo`, as a deliberate choice for this test site; every sample row is labeled and removable, and clear-samples keeps any room a real member joined (its listing is withdrawn, its sample members paused).
21. **No in-app notifications for direct texts.** The brokerage screens never show the core inbox; the live Messages badge covers it.

Known limits, accepted for the prototype: phones are not verified by SMS (someone could register another person's number); someone who knows a member's phone can trigger the PIN lockout; the remember-me cookie lasts until the PIN changes; knowing a member's phone and adding it to Contacts shows that the number is a member (as a messaging app does).

## Data model (migration 0039, additive, every table workspace scoped and prefixed `brk_`)

- `brk_members`: user_id (unique FK users, cascade), phone_e164 (unique per workspace), pin_hash, display_name, company, handle (unique per workspace, 4 chars from `23456789ABCDEFGHJKLMNPQRSTUVWXYZ`), role, is_manager, status (`active`, `disabled`), failed_pins, locked_until, hard_locked, invite_id, invited_by_id, last_login_at, created_at.
- `brk_invites`: token_hash (sha256, unique), token_prefix, kind (`join`, `pin_reset`), role (seller, buyer, broker or empty = registrant chooses), label, max_uses, uses, expires_at, revoked_at, created_by_id, member_id (pin_reset target), listing_id (a share invite lands on that deal), created_at.
- `brk_listings`: ref (public, `D-` plus 5 chars, unique per workspace), owner_id, energy_type, region, state, delivery_point, quantity, quantity_unit, shape, start_date, term_months, price, price_type, total_value, details, status (`active`, `paused`, `under_contract`, `closed`, `withdrawn`), is_sample, created_at, updated_at.
- `brk_contacts`: owner_id, name, phone_e164 (unique per owner), company, notes, created_at, updated_at.
- `brk_shares`: listing_id, from_id, contact_id (nullable), to_member_id (nullable), invite_id (nullable), note, created_at, seen_at.
- `brk_rooms`: listing_id, buyer_id, seller_id, broker_id (nullable), stage (`inquiry`, `negotiating`, `revealed`, `contract`, `closed`, `declined`), buyer_reveal_at, seller_reveal_at, created_at, updated_at, last_message_at. Unique (listing_id, buyer_id).
- `brk_messages`: room_id, sender_id (nullable for system lines), kind (`text`, `system`), body, created_at.
- `brk_room_reads`: room_id, member_id, last_read_at. Unique (room_id, member_id).
- `brk_documents`: room_id, uploader_id, filename, stored_name, content_type, size_bytes, sha256, created_at.

Numbers from forms go through `parse_finite`; columns are Float, Integer and Date.

## Pages (blueprint `brokerage`, prefix `/brokerage`, own mobile layout)

| Area | URL | Endpoint |
|---|---|---|
| Home (signed out: sign-in; signed in: role landing) | `/brokerage/` | `brokerage.home` |
| Sign in / out | `/brokerage/login`, POST `/brokerage/logout` | `brokerage.login`, `brokerage.logout` |
| Join from QR or share link | `/brokerage/join/<token>` | `brokerage.join` |
| PIN reset from a manager link | `/brokerage/pin/<token>` | `brokerage.pin_reset` |
| Me (profile, role, sign out) | `/brokerage/me` | `brokerage.me` |
| Browse deals with filters | `/brokerage/deals` | `brokerage.deals` |
| Deal detail | `/brokerage/deals/<ref>` | `brokerage.deal` |
| Post, edit, status, my listings | `/brokerage/sell`, `/brokerage/sell/new`, `/brokerage/sell/<ref>/edit`, POST `/brokerage/sell/<ref>/status` | `brokerage.my_listings`, `brokerage.listing_new`, `brokerage.listing_edit`, `brokerage.listing_status` |
| Contacts (brokers) | `/brokerage/contacts`, `/new`, `/<id>/edit`, POST `/<id>/delete` | `brokerage.contacts`, `brokerage.contact_new`, `brokerage.contact_edit`, `brokerage.contact_delete` |
| Share a deal (brokers) | `/brokerage/deals/<ref>/share` | `brokerage.share` |
| Shared with me | `/brokerage/shared` | `brokerage.shared` |
| Open a deal room ("I'm interested") | POST `/brokerage/deals/<ref>/interest` | `brokerage.room_open` |
| Inbox | `/brokerage/inbox` | `brokerage.inbox` |
| Deal room, messages, poll | `/brokerage/rooms/<id>`, POST `/rooms/<id>/messages`, GET `/rooms/<id>/messages` | `brokerage.room`, `brokerage.room_post`, `brokerage.room_messages` |
| Reveal, stage | POST `/rooms/<id>/reveal`, POST `/rooms/<id>/stage` | `brokerage.room_reveal`, `brokerage.room_stage` |
| Documents | POST `/rooms/<id>/documents`, GET `/documents/<id>` | `brokerage.doc_upload`, `brokerage.doc_download` |
| Messages (texts and deal rooms), new message, chat, poll, send, unread badge | `/brokerage/messages`, `/messages/new`, `/messages/to/<member_id>`, `/t/<id>`, `/t/<id>/poll`, POST `/t/<id>/send`, `/unread` | `brokerage.messages`, `brokerage.message_new`, `brokerage.message_to`, `brokerage.thread`, `brokerage.thread_poll`, `brokerage.thread_send`, `brokerage.unread` |
| Market at a glance | `/brokerage/market` (and the home page strip) | `brokerage.market` |
| Owner sets up Manager Mode | `/brokerage/setup` | `brokerage.setup` |
| Manager Mode | `/brokerage/manager`, `/manager/invites`, `/manager/invites/<id>`, POST `/manager/invites/<id>/revoke`, `/manager/members`, `/manager/members/<id>`, POST `/manager/members/<id>/<action>` | `brokerage.manager`, `brokerage.invites`, `brokerage.invite_show`, `brokerage.invite_revoke`, `brokerage.members`, `brokerage.member_show`, `brokerage.member_action` |

## Acceptance criteria

1. `/` redirects to `/brokerage/` when no enabled app serves `/`; `/homebase` shows the core landing page in every configuration; with all apps enabled `/` is still the demo page.
2. A valid invite page creates a member, a core user and a viewer membership in the `brokerage` workspace, signs them in and counts one use. Expired, revoked, used-up and unknown tokens show one "link no longer works" page. A weak PIN, a PIN mismatch, a bad phone or an already registered phone is refused without creating anything.
3. Phone plus PIN signs in. Wrong PINs lock as in decision 3, the error text is the same for an unknown phone and a wrong PIN, and a disabled or hard locked member cannot sign in.
4. Sellers and brokers can post, edit and change the status of their own listings only. Required: energy type, region, quantity with unit, start date, term in months. Details with a phone or email are refused. Numbers outside sane ranges are refused.
5. Every signed-in member can browse active listings filtered by region, energy type, quantity range, start date range, maximum term and price type, sorted newest, soonest start, largest or smallest, 20 per page. No page shows an owner's name, phone or company.
6. A buyer or broker taps "I'm interested" once per listing and lands in the deal room; the seller sees it in the inbox. A seller cannot open a room on their own listing.
7. Only the room's buyer, seller, broker and managers can read a room or its documents; everyone else gets 404. Before the reveal, messages with a phone or email are refused and parties appear by handle. After both agree, names, phones and companies show and uploads open.
8. Brokers manage their own contacts (no one else sees them) and share a deal with several contacts at once: members get a notification and a "Shared with me" entry; non-members get a single-use invite link and an `sms:` button.
9. Managers create and revoke invites with an on-page QR code, list members, disable and enable them, unlock them, change roles, and make a single-use PIN reset link with its own QR. Non-managers get 403 on every manager page.
10. Every page works at 360 px wide with no sideways scroll, inputs are at least 16 px (no iOS zoom), tap targets at least 44 px, and no page uses an inline script.
11. `flask brokerage make-manager` creates or promotes a member from prompted values; `flask brokerage sample-deals --yes` adds clearly labeled sample listings.

## Out of scope (listed for Danny as next steps)

SMS one-time codes, company or identity verification, e-signature, NDA click-through before details, buy-side requests (RFQs), saved searches and alerts, email or SMS notifications, commission tracking, audit log export, unit normalization across MWh, MW and MMBtu.

## Rollout

- Migration 0039 runs in `update.sh` after the automatic backup.
- New env setting `BROKERAGE_UPLOAD_DIR` (for example `$HOME/platform-data/brokerage-uploads`) in `platform.env` to turn on document uploads. Uploaded files are not in the SQLite backup; copy that folder too.
- After deploy, Danny turns on Manager Mode at `/brokerage/setup` (signed in with the core email login), or runs `flask brokerage make-manager` where a shell is available.
- Optional demo data: `flask brokerage seed-market --yes` (public reference figures with sources, fictional sample members and deals, all labeled Sample); `flask brokerage clear-samples --yes` removes them.
