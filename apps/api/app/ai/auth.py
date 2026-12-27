import base64, contextvars, hashlib, hmac, json, os, secrets, time
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..models import UserRecord
current_user_id = contextvars.ContextVar("digital_life_user_id", default=None)
current_session_id = contextvars.ContextVar("digital_life_session_id", default=None)
class InvalidCredentials(Exception): pass
def _secret():
    value = os.getenv("API_AUTH_TOKEN", "")
    if len(value) < 32: raise RuntimeError("API_AUTH_TOKEN must be configured")
    return value.encode()
def _b64(value): return base64.urlsafe_b64encode(value).rstrip(b"=").decode()
def _unb64(value): return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=64)
    return "scrypt$" + _b64(salt) + "$" + _b64(digest)
def verify_password(password, encoded):
    try:
        algorithm, salt, digest = encoded.split("$")
        if algorithm != "scrypt": return False
        actual = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=2**14, r=8, p=1, dklen=64)
        return hmac.compare_digest(actual, _unb64(digest))
    except (ValueError, TypeError): return False
def create_access_token(user_id, lifetime_seconds=28800):
    now = int(time.time())
    payload = _b64(json.dumps({"sub": user_id, "iat": now, "exp": now + lifetime_seconds, "jti": str(uuid4())}, separators=(",", ":")).encode())
    signed = ("v1." + payload).encode()
    signature = hmac.new(_secret(), signed, hashlib.sha256).digest()
    return "v1." + payload + "." + _b64(signature), now + lifetime_seconds, json.loads(_unb64(payload))["jti"]
def verify_access_token(token):
    try:
        version, payload, signature = token.split(".")
        if version != "v1": return None
        expected = hmac.new(_secret(), (version + "." + payload).encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(signature)): return None
        claims = json.loads(_unb64(payload))
        if not isinstance(claims.get("sub"), str) or int(claims.get("exp", 0)) <= int(time.time()): return None
        if not isinstance(claims.get("jti"), str): return None
        return claims
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, RuntimeError): return None
def authenticate_user(db: Session, username: str, password: str):
    user = db.scalar(select(UserRecord).where(UserRecord.username == username))
    if user is None or not user.is_active or not verify_password(password, user.password_hash): raise InvalidCredentials
    return user
