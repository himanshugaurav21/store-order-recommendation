"""Apply a SQL schema file to a Lakebase database via psycopg.

Usage:
    uv run --with 'psycopg[binary]' scripts/apply_lakebase_ddl.py \
        --host <PGHOST> --database <DB> --user <EMAIL> --token <OAUTH_TOKEN> \
        --sql-file scripts/sql/store_order_rec_schema.sql
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--database", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--sql-file", required=True)
    args = ap.parse_args()

    ddl = Path(args.sql_file).read_text()
    conninfo = (
        f"host={args.host} port=5432 dbname={args.database} "
        f"user={args.user} password={args.token} sslmode=require"
    )
    print(f"Connecting to {args.host}/{args.database} as {args.user}...")
    with psycopg.connect(conninfo, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(ddl)
        conn.commit()
    print("OK: DDL applied")
    return 0


if __name__ == "__main__":
    sys.exit(main())
