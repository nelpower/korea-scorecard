# Daily refresh integrity

A refresh only writes on a regular exchange session, at least ten minutes after the calendar's close. Pre-close attempts and holidays keep the existing output; a mismatched or missing current/prior source bar fails without replacing it. The dependency's XNAS calendar is the common US equities schedule, not an independent Nasdaq feed. The gate uses local session time, not the cron time. A same-session retry may fill gaps, but cannot drop previously available inputs.

The pinned bad daily rows (2026-12-01) are preserved verbatim in `data_history_quarantine.csv`, excluded from the active history. A later validated fresh row with previous-session provenance may replace a quarantined date. Historical rows outside the audit scope are not certified. The originally generated HTML/JSON remain as-is until the next successful, verified post-close refresh. Do not reinterpret those existing artifacts as corrected historical data.

Run the offline regression tests: `python -m unittest -v test_market_session`.
Korea validates the core stock/index pair dates before any write, rejects a material (>0.5%) conflict between valid KOSPI feeds, requires live flows and non-sticky breadth for entry gates, and will not infer a leverage trigger with L1 or L3 missing.
