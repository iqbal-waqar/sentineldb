"""Write the weekly misuse report from the audit log.

    python scripts/weekly_report.py --days 7 --out reports/weekly.md
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sentineldb.report import main  # noqa: E402

if __name__ == "__main__":
    main()
