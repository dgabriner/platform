# Reserved migration numbers (Platform Base)

Prime puts the reserved number in each lane's prompt. A lane uses only its number. Coder updates this file when a number is reserved or lands.

Current main head is `0046_wd_research_os`, which revises `0045_pb_os_links`.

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
| 0040 | cmd_procurement | commodities intelligence lane | 0039 | on main |
| 0041 | pf_research_terminal | cursor/portfolio-rebase-3721 (PR #37) | 0040 | on main |
| 0042 | re_acquisition_workbench | cursor/realestate-rebase-3721 (PR #34) | 0047 | on main |
| 0043 | opp_engine | cursor/opportunities-rebase-3721 (PR #35) | 0042 | on main |
| 0044 | meal_kitchen | cursor/meals-rebase-3721 (PR #39) | 0043 | on main |
| 0045 | pb_os_links | cursor/projects-rebase-3721 (PR #38) | 0044 | on main |
| 0046 | wd_research_os | cursor/worlddata-rebase-3721 (PR #36) | 0045 | on main |
| 0047 | brk_negotiations | cp3-negotiations (PR #32) | 0041 | on main |
| 0048 | ash_ashtanga | ash1-ashtanga-module (PR #46) | 0046 | on main |
| 0049 | ash_pose_details | ash2-pose-details | 0048 (current main head) | review |
| 0050 | next free | (unassigned) | 0049 | free |

Lanes without a migration reserve nothing.

PR #12 (`cursor/commodities-intel-d331`) used colliding `0039_cmd_procurement`. Commodities landed as `0040_cmd_procurement` through PR #30. Do not merge the old branch.

Seen on in-progress lanes before this reservation, and not valid on main:
- commodities used `0039_cmd_procurement`
- portfolio used `0039_pf_research_terminal`
- real estate used `0039_re_acquisition_workbench`
- opportunities used `0039_opp_engine`
- meals used `0039_meal_kitchen`
- World Data used `0039_wd_research_os`
- projects used more than one extra revision, including `0039_pb_goals`, `0039_pb_os`, `0044_pb_assignments`, and `0045_pb_os_links`

Those ids collide with brokerage `0039` or with another reserved lane. Each lane must keep only its reserved revision.
