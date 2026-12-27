"""Create or reset a SentinelDB web user.

    python scripts/create_user.py alice --role analyst
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sentineldb.auth import UserStore  # noqa: E402
from sentineldb.config import get_settings  # noqa: E402

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("username")
    p.add_argument("--role", choices=["admin", "analyst"], default="analyst")
    a = p.parse_args()
    UserStore(get_settings().app_database_url).create(a.username, getpass.getpass("Password: "), a.role)
    print(f"Saved {a.username} ({a.role})")
