# Legacy (Before SentinelDB)

The original files from the exercise, kept unchanged so the incident can be reproduced:

- `server.py`: the MCP server that connected as `erp_app` and ran any SQL in autocommit.
- `replay.py`: sends a recorded session through that server's `run_sql`.
- `tests/`: the original tests, which all passed while the database could be wiped.

Do not deploy these. `scripts/diagnose.py` uses the same behaviour on a scratch database to show the damage.
