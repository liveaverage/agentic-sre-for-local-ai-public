import hashlib
import hmac
import secrets
import time
import unicodedata

from fastapi import HTTPException


def token():
    return secrets.token_urlsafe(32)


def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password: str):
    salt = secrets.token_hex(16)
    value = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()
    return f"pbkdf2-sha256$600000${salt}${value}"


def password_matches(password: str, encoded: str):
    try:
        _, rounds, salt, expected = encoded.split("$")
        value = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds)).hex()
        return hmac.compare_digest(value, expected)
    except (ValueError, TypeError):
        return False


def display_name(value: str):
    value = unicodedata.normalize("NFKC", value).strip()
    if not 1 <= len(value) <= 32 or any(not (c.isalnum() or c in " '-_") for c in value):
        raise HTTPException(422, "Use a first name or alias, up to 32 letters, numbers, spaces or dashes.")
    return value


def now():
    return time.time()


def denied(message="Session ended or access not granted.", status=401):
    raise HTTPException(status, message)
