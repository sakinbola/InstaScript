import logging
from pathlib import Path
from typing import Iterator, Tuple
from instagrapi import Client
from instagrapi.exceptions import UserNotFound

log = logging.getLogger(__name__)

PAGE_SIZE = 200  # followers fetched per API call during snapshot


def build_snapshot(client: Client, target_username: str, limit: int, snapshot_path: Path) -> bool:
    """
    Fetches up to `limit` followers of target_username and writes them to snapshot_path.
    Each line: user_id,username
    Returns True on success, False if target not found.
    """
    log.info(f"  Resolving @{target_username}...")
    try:
        target_id = client.user_id_from_username(target_username)
    except UserNotFound:
        log.error(f"  Target account @{target_username} not found — check TARGET_USERNAME in .env")
        return False

    log.info(f"  Building snapshot (limit: {limit} followers)...")
    cursor = ""
    total = 0

    with snapshot_path.open("w") as f:
        while total < limit:
            batch_size = min(PAGE_SIZE, limit - total)
            users, cursor = client.user_followers_v1_chunk(target_id, max_amount=batch_size, max_id=cursor)
            for u in users:
                f.write(f"{u.pk},{u.username}\n")
            total += len(users)
            log.info(f"  Snapshotted {total}/{limit}...")
            if not cursor or not users:
                break

    log.info(f"  Snapshot complete — {total} followers saved to {snapshot_path.name}")
    return True


def iter_snapshot(snapshot_path: Path, offset: int) -> Iterator[Tuple[int, str]]:
    """Yields (user_id, username) from snapshot_path starting at line `offset`."""
    with snapshot_path.open("r") as f:
        for i, line in enumerate(f):
            if i < offset:
                continue
            line = line.strip()
            if not line:
                continue
            parts = line.split(",", 1)
            if len(parts) == 2:
                yield int(parts[0]), parts[1]
