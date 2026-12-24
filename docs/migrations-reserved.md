# Reserved migration numbers (Platform Base)

Prime puts the reserved number in each lane's prompt. A lane uses only its number. Coder updates this file when a number is reserved or lands.

Current main head is `0040_cmd_procurement` (on `0039_brk_brokerage`); `0047_brk_negotiations` (PR #32) revises 0040 and becomes the head when it lands.

While several lanes are open at once, each new revision uses its reserved id and sets `down_revision` to the current main head. After a lane lands, later lanes rebase and point `down_revision` at the new head. Do not reuse a revision id. Do not leave two heads on main.

| No. | Name | Branch / lane | Revises | State |
|-----|------|---------------|---------|-------|
| 0030 | re_watch_changes | C7 | 0029 | on main |
| 0031 | meals (C8) | c8-meals | 0030 | on main |
| 0032 | pb_areas_priority | pr7-daily-use | 0031 | on main |
| 0033 | re_drive_minutes | pr7-daily-use | 0032 | on main |
| 0034 | pf_cmd_pro | pr9 Portfolio+Commodities pro | 0033 | on main |
| 0035 | subject_alerts_signal | pr12 search-alerts-inbox | 0034 | on main |
| 0036 | user_settings | pr13 hardening-settings-selfhost | 0035 | on main |
| 0037 | opp_opportunities | pr14 Opportunity Watch | 0036 | on main |
| 0038 | wd_feed_demo | connect-keyless | 0037 | on main |
| 0039 | brk_brokerage | ab1-brokerage-prototype (PR #5) | 0038 | on main |
| 0040 | cmd_procurement | commodities intelligence lane (PR #30) | 0039 | on main |
| 0041 | pf_research_terminal | portfolio research lane | 0039 while parallel | reserved |
| 0042 | re_acquisition_workbench | real estate acquisition lane | 0039 while parallel | reserved |
| 0043 | opp_engine | opportunities engine lane | 0039 while parallel | reserved |
| 0044 | meal_kitchen | meals kitchen lane | 0039 while parallel | reserved |
| 0045 | pb_os_links | projects OS lane | 0039 while parallel | reserved |
| 0046 | wd_research_os | World Data research lane | 0039 while parallel | reserved |
| 0047 | brk_negotiations | cp3-negotiations (PR #32, Danny approved 2026-12-24) | 0040 | review |
| 0048 | next free | (unassigned) | after the chain lands | free |

Lanes without a migration reserve nothing.

PR #12 (`cursor/commodities-intel-d331`) still uses `0039_cmd_procurement` revising `0038_wd_feed_demo`. That revision cannot land while main head is `0039_brk_brokerage`.

Seen on in-progress lanes before this reservation, and not valid on main:
- commodities used `0039_cmd_procurement`
- portfolio used `0039_pf_research_terminal`
- real estate used `0039_re_acquisition_workbench`
- opportunities used `0039_opp_engine`
- meals used `0039_meal_kitchen`
- World Data used `0039_wd_research_os`
- projects used more than one extra revision, including `0039_pb_goals`, `0039_pb_os`, `0044_pb_assignments`, and `0045_pb_os_links`

Those ids collide with brokerage `0039` or with another reserved lane. Each lane must keep only its reserved revision.
