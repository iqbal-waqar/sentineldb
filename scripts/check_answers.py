"""Compare the assistant's recorded answers (sessions/questions.jsonl) with hand-written SQL.

    python scripts/check_answers.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sentineldb.answers import main  # noqa: E402

if __name__ == "__main__":
    main()
