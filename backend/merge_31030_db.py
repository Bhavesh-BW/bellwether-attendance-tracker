"""Safely merge Medanta RGB enrolled profiles and 2026-12-02 check-in/out data into a target face_tracker.db.

Preserves all existing server organizations, auto-enrolled profiles (is_enrolled = 0),
cameras, watchlist/alerts, zone intrusions, and prior attendance records.
"""

import argparse
import datetime
import shutil
import sqlite3
from pathlib import Path


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def merge_bundle(target_db: Path, bundle_db: Path, replace_medanta_enrolled: bool = False) -> None:
    if not target_db.exists():
        raise FileNotFoundError(f"Target DB not found: {target_db}")
    if not bundle_db.exists():
        raise FileNotFoundError(f"Bundle DB not found: {bundle_db}")

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = target_db.with_name(f"{target_db.name}.bak_{stamp}")
    shutil.copy2(target_db, backup_path)
    print(f"[BACKUP] Created {backup_path}")

    b_conn = sqlite3.connect(f"file:{bundle_db}?mode=ro", uri=True)
    b_conn.row_factory = sqlite3.Row
    t_conn = sqlite3.connect(str(target_db), timeout=30.0)
    t_conn.row_factory = sqlite3.Row

    try:
        with t_conn:
            # 1. Ensure organization metadata exists without overwriting server entries
            t_org_cols = _table_columns(t_conn, "orgs")
            b_org_cols = set(_table_columns(b_conn, "orgs"))
            common_org_cols = [c for c in t_org_cols if c in b_org_cols]
            if common_org_cols:
                cols_sql = ",".join(common_org_cols)
                ph = ",".join(["?"] * len(common_org_cols))
                for r in b_conn.execute(f"SELECT {cols_sql} FROM orgs").fetchall():
                    t_conn.execute(
                        f"INSERT OR IGNORE INTO orgs ({cols_sql}) VALUES ({ph})",
                        [r[c] for c in common_org_cols],
                    )

            # 2. Optionally purge old Medanta enrolled (e.g., stale BGR) profiles while preserving auto-enrolled rows
            if replace_medanta_enrolled:
                deleted = t_conn.execute(
                    "DELETE FROM unique_visitors WHERE org_id='medanta' AND is_enrolled=1"
                ).rowcount
                print(f"[CLEANUP] Removed {deleted} existing medanta enrolled rows")

            # 3. Upsert enrolled RGB Medanta profiles by column intersection
            t_uv_cols = _table_columns(t_conn, "unique_visitors")
            b_uv_cols = set(_table_columns(b_conn, "unique_visitors"))
            common_uv = [c for c in t_uv_cols if c in b_uv_cols]
            uv_sql = ",".join(common_uv)
            uv_ph = ",".join(["?"] * len(common_uv))

            b_uv_rows = b_conn.execute(f"SELECT {uv_sql} FROM unique_visitors").fetchall()
            t_conn.executemany(
                f"INSERT OR REPLACE INTO unique_visitors ({uv_sql}) VALUES ({uv_ph})",
                [[r[c] for c in common_uv] for r in b_uv_rows],
            )
            print(f"[PROFILES] Upserted {len(b_uv_rows)} medanta RGB enrolled profiles")

            valid_ids = {
                r[0] for r in t_conn.execute("SELECT id FROM unique_visitors").fetchall()
            }

            # 4. Merge daily_attendance without clobbering existing server check-in/out rows
            t_da_cols = [c for c in _table_columns(t_conn, "daily_attendance") if c != "id"]
            b_da_cols = set(_table_columns(b_conn, "daily_attendance"))
            common_da = [c for c in t_da_cols if c in b_da_cols]
            da_sql = ",".join(common_da)
            da_ph = ",".join(["?"] * len(common_da))

            existing_att = {
                (r[0], r[1]): dict(r)
                for r in t_conn.execute(
                    "SELECT employee_id, date, check_in_time, check_out_time FROM daily_attendance"
                ).fetchall()
            }

            inserted_att = 0
            skipped_orphan_att = 0
            for r in b_conn.execute("SELECT * FROM daily_attendance").fetchall():
                d = dict(r)
                eid = d["employee_id"]
                if eid not in valid_ids:
                    skipped_orphan_att += 1
                    continue
                key = (eid, d["date"])
                if key in existing_att:
                    cur_row = existing_att[key]
                    if not cur_row.get("check_in_time") and d.get("check_in_time"):
                        t_conn.execute(
                            "UPDATE daily_attendance SET check_in_time=?, check_in_camera=?, check_in_camera_name=? WHERE employee_id=? AND date=?",
                            (d.get("check_in_time"), d.get("check_in_camera"), d.get("check_in_camera_name"), eid, d["date"]),
                        )
                    if not cur_row.get("check_out_time") and d.get("check_out_time"):
                        t_conn.execute(
                            "UPDATE daily_attendance SET check_out_time=?, check_out_camera=?, check_out_camera_name=? WHERE employee_id=? AND date=?",
                            (d.get("check_out_time"), d.get("check_out_camera"), d.get("check_out_camera_name"), eid, d["date"]),
                        )
                    continue
                t_conn.execute(
                    f"INSERT INTO daily_attendance ({da_sql}) VALUES ({da_ph})",
                    [d.get(c) for c in common_da],
                )
                existing_att[key] = d
                inserted_att += 1
            print(
                f"[ATTENDANCE] Inserted {inserted_att} attendance rows (skipped {skipped_orphan_att} missing-profile rows)"
            )

            # 5. Merge visitor_sightings deduplicated on (visitor_id, camera_id, timestamp)
            t_vs_cols = [c for c in _table_columns(t_conn, "visitor_sightings") if c != "id"]
            b_vs_cols = set(_table_columns(b_conn, "visitor_sightings"))
            common_vs = [c for c in t_vs_cols if c in b_vs_cols]
            vs_sql = ",".join(common_vs)
            vs_ph = ",".join(["?"] * len(common_vs))

            existing_sight = {
                (r[0], r[1], r[2])
                for r in t_conn.execute(
                    "SELECT visitor_id, camera_id, timestamp FROM visitor_sightings"
                ).fetchall()
            }

            inserted_sight = 0
            skipped_orphan_sight = 0
            for r in b_conn.execute("SELECT * FROM visitor_sightings").fetchall():
                d = dict(r)
                vid = d["visitor_id"]
                if vid not in valid_ids:
                    skipped_orphan_sight += 1
                    continue
                skey = (vid, d["camera_id"], d["timestamp"])
                if skey in existing_sight:
                    continue
                t_conn.execute(
                    f"INSERT INTO visitor_sightings ({vs_sql}) VALUES ({vs_ph})",
                    [d.get(c) for c in common_vs],
                )
                existing_sight.add(skey)
                inserted_sight += 1
            print(
                f"[SIGHTINGS] Inserted {inserted_sight} sighting rows (skipped {skipped_orphan_sight} missing-profile rows)"
            )

        summary = [
            tuple(r) for r in t_conn.execute(
                "SELECT COALESCE(org_id, ''), is_enrolled, COUNT(*) FROM unique_visitors GROUP BY COALESCE(org_id, ''), is_enrolled"
            ).fetchall()
        ]
        print("[POST-MERGE unique_visitors]:", summary)
    finally:
        b_conn.close()
        t_conn.close()


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Merge Medanta RGB profiles and 2026-12-02 attendance into server DB")
    parser.add_argument("--target", type=Path, default=here / "face_tracker.db", help="Path to server face_tracker.db")
    parser.add_argument(
        "--bundle",
        type=Path,
        default=here / "medanta_31030_sync_2026-12-02.db",
        help="Path to exported sync bundle DB",
    )
    parser.add_argument(
        "--replace-medanta-enrolled",
        action="store_true",
        help="Delete existing org_id='medanta' is_enrolled=1 rows before inserting (preserves auto-enrolled rows)",
    )
    args = parser.parse_args()
    merge_bundle(args.target, args.bundle, args.replace_medanta_enrolled)


if __name__ == "__main__":
    main()
