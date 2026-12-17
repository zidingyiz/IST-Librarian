"""One-time, backup-first migration audit for Phase 1 ownership columns."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil

from auth.database import (
    DEFAULT_CONVERSATIONS_DB,
    DEFAULT_USERS_DB,
    conversations_connection,
    initialize_databases,
)


def migrate(
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
    users_db: Path = DEFAULT_USERS_DB,
    backup_root: Path | None = None,
) -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_dir = (backup_root or conversations_db.parent / "migration_backups") / stamp
    backup_dir.mkdir(parents=True, exist_ok=False)
    for source in (conversations_db, users_db):
        if source.exists():
            shutil.copy2(source, backup_dir / source.name)
    initialize_databases(users_db=users_db, conversations_db=conversations_db)
    with conversations_connection(conversations_db) as connection:
        counts = {
            str(row["owner_type"]): int(row["count"])
            for row in connection.execute(
                "SELECT owner_type, COUNT(*) AS count FROM conversations GROUP BY owner_type"
            )
        }
        unresolved = [
            dict(row)
            for row in connection.execute(
                """SELECT id, user_id, owner_id, timestamp
                   FROM conversations WHERE owner_type = 'legacy_unresolved'
                   ORDER BY id"""
            )
        ]
    audit = {
        "migration": "phase1_identity_ownership",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "backup_dir": str(backup_dir.resolve()),
        "rollback": "Stop the app and restore the copied database files from backup_dir.",
        "owner_counts": counts,
        "unresolved_rows": unresolved,
    }
    audit_path = backup_dir / "migration_audit.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--conversations-db", type=Path, default=DEFAULT_CONVERSATIONS_DB)
    parser.add_argument("--users-db", type=Path, default=DEFAULT_USERS_DB)
    parser.add_argument("--backup-root", type=Path)
    args = parser.parse_args()
    print(json.dumps(migrate(args.conversations_db, args.users_db, args.backup_root), ensure_ascii=False, indent=2))
