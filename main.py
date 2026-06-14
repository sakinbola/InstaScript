#!/usr/bin/env python3
import os
import json
import time
import signal
import logging
import argparse
from pathlib import Path
from dotenv import load_dotenv

from auth import get_client
from scraper import build_snapshot, iter_snapshot
from follower import follow_user
from rate_limiter import RateLimiter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

FOLLOWED_FILE = Path(__file__).parent / "followed.txt"
SNAPSHOT_FILE = Path(__file__).parent / "snapshot.txt"
STATE_FILE    = Path(__file__).parent / "state.json"

running = True
_shutdown_count = 0


def handle_exit(sig, frame):
    global running, _shutdown_count
    _shutdown_count += 1
    if _shutdown_count == 1:
        log.info("  Graceful shutdown — finishing current action. Ctrl+C again to force quit.")
        running = False
    else:
        log.info("  Force quit.")
        raise SystemExit(1)


signal.signal(signal.SIGINT, handle_exit)
signal.signal(signal.SIGTERM, handle_exit)


def section(title: str):
    log.info("")
    log.info("=" * 50)
    log.info(f"  {title}")
    log.info("=" * 50)


def load_followed() -> set:
    if not FOLLOWED_FILE.exists():
        log.info("  No followed.txt found — starting fresh")
        return set()
    ids = set()
    for line in FOLLOWED_FILE.read_text().splitlines():
        line = line.strip()
        if line.isdigit():
            ids.add(int(line))
    log.info(f"  Loaded {len(ids)} previously followed accounts from followed.txt")
    return ids


def save_followed(user_id: int):
    with FOLLOWED_FILE.open("a") as f:
        f.write(f"{user_id}\n")


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"batch_offset": 0, "target_username": None}
    try:
        return json.loads(STATE_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        log.warning("  state.json unreadable — resetting")
        return {"batch_offset": 0, "target_username": None}


def save_state(batch_offset: int, target_username: str):
    STATE_FILE.write_text(json.dumps({
        "batch_offset": batch_offset,
        "target_username": target_username,
    }, indent=2))


def snapshot_line_count() -> int:
    if not SNAPSHOT_FILE.exists():
        return 0
    with SNAPSHOT_FILE.open("r") as f:
        return sum(1 for line in f if line.strip())


def main():
    parser = argparse.ArgumentParser(description="Auto-follow Instagram followers of a target account.")
    parser.add_argument("--env", default=str(Path(__file__).parent / ".env"), help="Path to your .env file (default: .env next to the script)")
    parser.add_argument("--target", help="Target Instagram username to scrape followers from")
    parser.add_argument("--rate", type=int, help="Max follows per hour (default: 50)")
    parser.add_argument("--batch-size", type=int, help="Followers to process per batch (default: BATCH_SIZE in .env or 100)")
    parser.add_argument("--snapshot-limit", type=int, help="Max followers to snapshot (default: SNAPSHOT_LIMIT in .env or 5000)")
    args = parser.parse_args()

    load_dotenv(dotenv_path=args.env)

    target         = args.target or os.getenv("TARGET_USERNAME")
    rate           = args.rate or int(os.getenv("FOLLOW_RATE", 50))
    batch_size     = args.batch_size or int(os.getenv("BATCH_SIZE", 100))
    snapshot_limit = args.snapshot_limit or int(os.getenv("SNAPSHOT_LIMIT", 5000))

    if not target:
        log.error("TARGET_USERNAME not set in .env")
        return

    section("STARTING UP")
    client = get_client()
    limiter = RateLimiter(per_hour=rate)

    log.info(f"  Account         : {os.getenv('IG_USERNAME')}")
    log.info(f"  Target          : @{target}")
    log.info(f"  Rate            : {rate} follows/hr (~{3600/rate:.0f}s between each)")
    log.info(f"  Batch size      : {batch_size}")
    log.info(f"  Snapshot limit  : {snapshot_limit}")

    section("LOADING FOLLOW HISTORY")
    followed_ids: set = load_followed()

    state = load_state()

    # Reset if target changed or no snapshot exists
    if state.get("target_username") != target or not SNAPSHOT_FILE.exists():
        if state.get("target_username") and state["target_username"] != target:
            log.info(f"  Target changed from @{state['target_username']} to @{target} — rebuilding snapshot")
        section("BUILDING SNAPSHOT")
        success = build_snapshot(client, target, snapshot_limit, SNAPSHOT_FILE)
        if not success:
            return
        state = {"batch_offset": 0, "target_username": target}
        save_state(**state)

    batch_offset   = state["batch_offset"]
    session_followed = 0
    batch_number   = batch_offset // batch_size + 1

    while running:
        total_lines = snapshot_line_count()

        if batch_offset >= total_lines:
            section("SNAPSHOT EXHAUSTED — REBUILDING")
            log.info("  All followers in snapshot have been processed. Fetching a fresh snapshot...")
            SNAPSHOT_FILE.unlink(missing_ok=True)
            success = build_snapshot(client, target, snapshot_limit, SNAPSHOT_FILE)
            if not success:
                return
            batch_offset = 0
            batch_number = 1
            save_state(batch_offset=0, target_username=target)
            total_lines = snapshot_line_count()

        section(f"BATCH {batch_number} — lines {batch_offset + 1}–{min(batch_offset + batch_size, total_lines)} of {total_lines}")

        batch = list(iter_snapshot(SNAPSHOT_FILE, batch_offset))[:batch_size]
        unfollowed = [(uid, uname) for uid, uname in batch if uid not in followed_ids]

        log.info(f"  Batch size       : {len(batch)}")
        log.info(f"  Already followed : {len(batch) - len(unfollowed)}")
        log.info(f"  To follow        : {len(unfollowed)}")

        if unfollowed:
            section(f"FOLLOWING — {len(unfollowed)} accounts queued")
            for i, (user_id, username) in enumerate(unfollowed):
                if not running:
                    break

                if i > 0:
                    secs = int(limiter.interval)
                    log.info(f"  Waiting ~{secs}s before next follow...")
                    count = limiter.wait()
                else:
                    limiter._count += 1
                    count = limiter._count

                try:
                    success, reason = follow_user(client, user_id, username)
                except Exception:
                    log.error("  Unrecoverable error — stopping.")
                    return

                if success:
                    followed_ids.add(user_id)
                    save_followed(user_id)
                    session_followed += 1
                    action = "Request sent" if "request" in reason else "Followed"
                    log.info(f"  [{count}/{rate}]  {action} @{username}  (session: {session_followed}  |  all-time: {len(followed_ids)})")
                else:
                    log.info(f"  [{count}/{rate}]  Skipped @{username} — {reason}")
        else:
            log.info("  All followers in this batch already followed — moving to next batch")

        batch_offset += batch_size
        batch_number += 1
        save_state(batch_offset=batch_offset, target_username=target)

        if running:
            section("BATCH COMPLETE")
            log.info(f"  Followed this session : {session_followed}")
            log.info(f"  All-time followed     : {len(followed_ids)}")
            log.info(f"  Next batch offset     : {batch_offset}/{total_lines}")
            log.info(f"  Sleeping 5 min before next batch...")
            time.sleep(300)


if __name__ == "__main__":
    main()
