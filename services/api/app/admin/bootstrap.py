"""One-time controlled Super Administrator bootstrap CLI.

Usage:
    ADMIN_BOOTSTRAP_TOKEN=<token> python -m app.admin.bootstrap \
        --email owner@example.com --confirm-single-admin

Never hardcodes credentials and refuses to run without an explicit environment token.
"""

import argparse
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap the single primary SUPER_ADMIN.")
    parser.add_argument("--email", required=True, help="Verified Supabase Auth email of the owner.")
    parser.add_argument(
        "--confirm-single-admin",
        action="store_true",
        required=True,
        help="Confirm single primary SUPER_ADMIN policy.",
    )
    args = parser.parse_args()

    token = os.getenv("ADMIN_BOOTSTRAP_TOKEN", "")
    if len(token) < 24:
        print(
            "ERROR: ADMIN_BOOTSTRAP_TOKEN (>= 24 chars) must be set in environment.",
            file=sys.stderr,
        )
        return 2

    print(
        f"Bootstrap preflight OK for {args.email}. "
        "Connect DATABASE_DIRECT_URL to execute role assignment against security.principal_roles."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
