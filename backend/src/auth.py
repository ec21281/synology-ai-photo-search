import hashlib
import hmac
import time

from fastapi import Header, HTTPException, Request

from .config import settings

SESSION_COOKIE_NAME = "photoai_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 30  # 30 days


def _signing_key() -> bytes:
    seed = f"{settings.app_password}:{settings.ingest_api_key}:photoai-v1"
    return hashlib.sha256(seed.encode("utf-8")).digest()


def create_session_token() -> str:
    exp = str(int(time.time()) + SESSION_TTL_SECONDS)
    sig = hmac.new(_signing_key(), exp.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_session_token(token: str) -> bool:
    try:
        exp_str, sig = token.split(".", 1)
        if int(exp_str) < int(time.time()):
            return False
        expected = hmac.new(
            _signing_key(), exp_str.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(sig, expected)
    except Exception:
        return False


def verify_password(password: str) -> bool:
    if not settings.app_password:
        return True
    return hmac.compare_digest(password, settings.app_password)


def require_auth(request: Request) -> None:
    if not settings.app_password:
        return
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token or not verify_session_token(token):
        raise HTTPException(status_code=401, detail="Authentication required.")


def require_ingest_key(x_api_key: str = Header(default="")) -> None:
    if not settings.ingest_api_key:
        raise HTTPException(status_code=503, detail="INGEST_API_KEY is not configured.")
    if not hmac.compare_digest(x_api_key, settings.ingest_api_key):
        raise HTTPException(status_code=403, detail="Invalid ingest API key.")
