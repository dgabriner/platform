# Anonymous Brokerage

Phone-first marketplace for energy deals. Spec and decisions: `docs/specs/ab1-brokerage-prototype.md`.

## Who does what

- **Sellers** post deals (energy type, region, quantity, start date, term, price, total value, details).
- **Buyers** browse deals by region, size, start date, term and price type, and tap "I'm interested".
- **Brokers** keep a private contact list (name plus phone) and share deals with contacts; brokers can also post and buy.
- **Managers** (Manager Mode) make QR invites, manage members, unlock accounts and send PIN reset links.

Everyone appears as a handle (Seller K7F2) until both sides of a deal room agree to share who they are.

## Layout of this app

| Path | What |
|---|---|
| `constants.py` | Choice lists and limits |
| `access.py` | Brokerage workspace, phones, PINs, tokens, contact-info check, member gate decorators |
| `services.py` | Create members, invites (HMAC-derived tokens), PIN lockout, sign-in |
| `queries.py` | Visibility rules for listings and rooms, unread counts, party labels |
| `links.py` | Absolute links and QR codes (segno SVG) |
| `listing_form.py` | Listing form parsing and validation |
| `uploads.py` | Deal-room document checks and storage (`BROKERAGE_UPLOAD_DIR`) |
| `views/` | One blueprint `brokerage` (prefix `/brokerage`), one module per area, plus `cli.py` |
| `templates/brokerage/` | `layout.html` (own mobile layout), `_macros.html`, one folder per area |
| `static/` | `brk.css`, `brk.js` (no inline scripts anywhere), icon and home-screen manifest |

## Commands

```
flask brokerage make-manager          # prompts for phone, name and PIN (hidden)
flask brokerage sample-deals --yes    # six labeled sample listings
flask brokerage seed-market --yes     # reference prices, sample members, 46 sample deals, rooms;
                                      # asks for a primary broker's phone (blank skips) for contacts and texts
flask brokerage clear-samples --yes   # removes every sample row, nothing else
# Signed-in members can also hide samples for this browser with the Samples switch.
pytest platform_app/apps/brokerage
```

## Settings

- `BROKERAGE_UPLOAD_DIR`: folder for deal-room documents, outside the release. Unset: uploads off.
- `BROKERAGE_PUBLIC_URL`: scheme and host for invite and share links (for example `https://platform.sourflour.org`).
