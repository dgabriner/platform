# Spec NNNN: <short title>

- **Requested by:** <Danny / Real Estate bot / ...>   **Owner (builder):** <Coder bot>
- **App:** <core | demo | commodities | portfolio | realestate | meals | projects>
- **Risk tier:** <T0 to T3>   **Date:** <YYYY-MM-DD>

## Outcome (one sentence, observable)

## Why now

## Scope
- In:
- Out (non-goals):

## Allowed paths
- 

## Forbidden
- Cross-app imports, live API calls in tests, hard-coded personal preferences, hotspot files without approval

## Data and sources (if any)
| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|

## Acceptance criteria (testable)
1. Given ..., when ..., then ...
2. 

## Test plan
- Unit:
- API:
- E2E (if UI):

## Rollout
- Feature flag: `<APP>_<FEATURE>_ENABLED` default off
- Migration plan (expand, migrate, contract):

## Open questions (must be empty or answered before build)


## Permission boundary
The assistant may:
- [ ] Read repository files
- [ ] Propose a plan
- [ ] Edit named files (list under Allowed paths)
- [ ] Run local checks (`make check`, focused pytest, ruff)
- [ ] Install dependencies (normally unchecked)
- [ ] Use network access (normally unchecked)
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)

## Verification evidence
- Baseline command and result (`make check` or `STRICT=1 make check`):
- Focused test command and result:
- Lint / type / migrations / secrets:
- Manual / user-path check:

## AI contract pointer
For the fuller AI change-contract template (team corpus, not in this repo) see `/workspace/ai-development-upgrade/11-templates/change-contract.md`.
