# Reserved migration numbers (Platform Base)

Prime puts the reserved number in each lane's prompt. A lane uses only its number, and its down_revision is the number before it. Coder updates this file when a number is reserved or lands.

| No. | Name | Branch / lane | Revises | State |
|-----|------|---------------|---------|-------|
| 0030 | re_watch_changes | C7 | 0029 | on main |
| 0031 | meals (C8) | c8-meals | 0030 | on main |
| 0032 | pb_areas_priority | pr7-daily-use (PR #7) | 0031 | on main |
| 0033 | re_drive_minutes | pr7-daily-use (PR #7) | 0032 | on main |
| 0034 | pf_cmd_pro (was 0031) | pr9 (PR #9 Portfolio+Commodities pro, bc-ff92b68d) | 0033 | on main |
| 0035 | subject_alerts_signal (PR #12 search-alerts-inbox, bc-4d9d8bca, was 0031) | pr12 | 0034 | review (also adds notifications.emailed_at) |
| 0036 | user_settings (PR #13 hardening-settings-selfhost, bc-f94ece93, was 0031) | pr13 | 0035 | review |
| 0037 | opp_opportunities (PR #14 Opportunity Watch, bc-ce8e7ee9) | pr14 | 0036 on pr13 (0035 on pr12, 0034 on main) | on main |
| 0038 | wd_feed_demo | connect-keyless | 0037 | review |
| 0039 | brk_brokerage (Anonymous Brokerage prototype) | ab1-brokerage-prototype | 0038 | on main |
| 0040 | cmd_procurement | commodities intelligence lane | 0039 while parallel | reserved |
| 0041 | pf_research_terminal | portfolio research lane | 0039 while parallel | reserved |
| 0042 | re_acquisition_workbench | real estate acquisition lane | 0039 while parallel | reserved |
| 0043 | opp_engine | opportunities engine lane | 0039 while parallel | reserved |
| 0044 | meal_kitchen | meals kitchen lane | 0039 while parallel | reserved |
| 0045 | pb_os_links | cursor/projects-rebase-3721 | 0039 | in progress |
| 0046 | wd_research_os | World Data research lane | 0039 while parallel | reserved |
| 0047 | next free | (unassigned) | 0046 after the chain lands | free |

Lanes without a migration (finite-parse, ui-pro, real-data, L3, script branches) reserve nothing.
