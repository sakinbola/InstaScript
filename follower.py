import logging
from instagrapi import Client
from instagrapi.exceptions import UserNotFound, FeedbackRequired, ClientError

log = logging.getLogger(__name__)


def follow_user(client: Client, user_id: int, username: str) -> tuple[bool, str]:
    """
    Returns (success, reason).
    success=True  means a follow or follow request was sent.
    success=False means the account was skipped with a reason.
    """
    try:
        client.user_follow(user_id)
        return True, "followed"
    except UserNotFound:
        return False, "account not found"
    except FeedbackRequired:
        log.error("Instagram flagged this account — stopping to avoid ban")
        raise
    except ClientError as e:
        return False, f"client error: {e}"
