"""Replay Monday's recorded session through SentinelDB and show what happened to each call.

    python scripts/replay_monday.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sentineldb.replay import main  # noqa: E402

if __name__ == "__main__":
    main()
