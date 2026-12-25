# Counterparty demo walkthrough

A 10 minute path through the product for an experienced energy or environmental commodities broker. Everything shown runs on the sample market: fictional members, listings and negotiations, labeled **Sample**, built from public market information. No price on these pages is a current market price, and nothing in Counterparty executes, confirms or settles a trade.

## Before the demo

1. Load the sample market once (Danny, on the server): `flask brokerage seed-market --yes --broker-phone <your phone>`. It adds about 10 fictional members, the sample listings, deal rooms at every stage with proposals, counters, an expired firm offer and one agreed deal, plus your own sample contacts and texts.
2. Sign in at `/brokerage/login` with your own phone and PIN. A manager account sees The Desk and every room ("All rooms").
3. Remove it all later with `flask brokerage clear-samples --yes`. Rooms that a real member joined are kept.

## The path

1. **Sign-in.** Point out the privacy and scope statements: market label instead of name, who can see identity, and "records, does not execute".
2. **Overview.** Market at a glance (counts and listings by instrument), your desk, the latest listings with the "not executable quotes" line, and public reference prices with sources and confidence.
3. **Market Book.** Instrument tabs, filters, and one aligned row per listing: side, instrument, region, delivery and tenor, volume, unit price with its unit, notional (volume units at a fixed price only), Firm while a firm limit runs. Press `j` and `k`, then `Enter`. On a wide screen the row opens beside the book; `Esc` closes it.
4. **Instrument page.** Asking-price block, commercial terms sheet, next step, and "What this is". Other listings of the same type and region are shown for context only, not as comparable prices.
5. **A negotiation.** Open Negotiations, then a sample room (as a manager, "All rooms"). Show:
   - proposal cards in the conversation;
   - "Was" and "Listed" lines that show what changed between revisions;
   - firm terms with a time limit, and one that expired;
   - the terms panel with the negotiation history;
   - "Accept terms" records who and when; names stay hidden until both sides agree to share them.
6. **The Desk** (managers). Queues worked out from recorded terms and dates: firm terms expiring within 24 hours, terms awaiting a response, agreed but names not shared, quiet inquiries. They are prompts for a broker's judgment, not matches.
7. **Market Intelligence.** Brokerage activity (deal board, listed-ask price bands, start quarters, pipeline) beside public reference figures, each with its source, date and confidence.
8. **Phone.** Repeat 3 and 5 on a phone: the book becomes compact records, the room shows a terms strip under the header, and the bottom bar holds the five most used places.

## Questions worth asking the broker

- Which fields does a counter usually change, and which are missing (credit terms, registry, vintage, delivery point detail)?
- Would you expect buying interest (bids) in the same book, and how should a two-sided market display when the instruments differ?
- What should The Desk flag first on a Monday morning?
- When names are shared, what does your counterparty check before credit and paper?
