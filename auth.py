import os
import logging
from pathlib import Path
from instagrapi import Client
from instagrapi.exceptions import LoginRequired, TwoFactorRequired

try:
    import pyotp
    PYOTP_AVAILABLE = True
except ImportError:
    PYOTP_AVAILABLE = False

SESSION_FILE = Path("session.json")
log = logging.getLogger(__name__)


def _challenge_code_handler(username, choice):
    log.info(f"  Instagram sent a verification code to your {choice}")
    return input(f"  Enter the code sent to your {choice}: ").strip()


def _get_2fa_code() -> str:
    totp_secret = os.getenv("IG_TOTP_SECRET", "").strip()
    if totp_secret and PYOTP_AVAILABLE:
        log.info("  Generating 2FA code from TOTP secret...")
        return pyotp.TOTP(totp_secret).now()
    return input("  Enter 2FA code: ").strip()


def get_client() -> Client:
    cl = Client()
    cl.challenge_code_handler = _challenge_code_handler

    session_id = os.getenv("IG_SESSIONID", "").strip()
    if session_id:
        log.info("  Logging in via session ID...")
        cl.login_by_sessionid(session_id)
        cl.dump_settings(SESSION_FILE)
        log.info("  Login successful via session ID")
        return cl

    if SESSION_FILE.exists():
        log.info("  Found saved session — attempting to restore...")
        cl.load_settings(SESSION_FILE)
        try:
            cl.get_timeline_feed()
            log.info("  Session restored successfully, skipping login")
            return cl
        except LoginRequired:
            log.info("  Saved session expired — logging in fresh")
        except Exception as e:
            log.info(f"  Session test failed ({e}) — logging in fresh")

    log.info(f"  Logging in as @{os.getenv('IG_USERNAME')}...")
    try:
        cl.login(os.getenv("IG_USERNAME"), os.getenv("IG_PASSWORD"))
    except TwoFactorRequired:
        log.info("  2FA required")
        code = _get_2fa_code()
        cl.login(os.getenv("IG_USERNAME"), os.getenv("IG_PASSWORD"), verification_code=code)

    cl.dump_settings(SESSION_FILE)
    log.info("  Login successful — session saved to session.json")
    return cl
