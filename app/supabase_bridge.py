# -*- coding: utf-8 -*-
import base64
import hashlib
import hmac
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from typing import Dict, Any, Optional, List


def _load_env():
    env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    if os.path.exists(env_file):
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


_load_env()

SUPABASE_URL = os.getenv("EXTERNAL_SUPABASE_URL") or os.getenv("SUPABASE_URL", "http://127.0.0.1:8000")
SUPABASE_PUBLISHABLE_KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_qYeXVnqCOngD3NkLzWChmk_wCsIHevt")
# Security: NEVER hardcode a live service_role JWT secret in source control.
# Set SUPABASE_SECRET_KEY / EXTERNAL_SUPABASE_SECRET_KEY in the server's .env.
SUPABASE_SECRET_KEY = (os.getenv("EXTERNAL_SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SECRET_KEY") or "").strip()
SUPABASE_JWT_SECRET = (os.getenv("SUPABASE_JWT_SECRET") or os.getenv("JWT_SECRET") or "").strip()
ADMIN_EMAIL = (os.getenv("ENGBOT_ADMIN_EMAIL") or "ananiadevsurashvili@gmail.com").strip().lower()
ADMIN_USER_ID = (os.getenv("ENGBOT_ADMIN_USER_ID") or "2b4b9033-8527-4e51-b2c8-9a72f5a47412").strip()

_TOKEN_VERIFY_LOCK = threading.Lock()
_TOKEN_VERIFY_CACHE: "OrderedDict[str, tuple[float, Optional[Dict[str, Any]]]]" = OrderedDict()
_TOKEN_VERIFY_CACHE_MAX = 256
_MAX_JWT_LEN = 16384


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _check_jwt_time_claims(claims: Dict[str, Any], now_ts: Optional[float] = None) -> tuple[bool, Optional[float]]:
    """Validate JWT `exp` and `nbf` claims strictly. Returns (ok, exp_epoch_or_none)."""
    cur = time.time() if now_ts is None else now_ts
    exp_val: Optional[float] = None
    if "exp" in claims and claims["exp"] is not None:
        raw_exp = claims["exp"]
        if isinstance(raw_exp, bool):
            return False, None
        try:
            exp_val = float(raw_exp)
        except (TypeError, ValueError):
            return False, None
        if not math.isfinite(exp_val) or exp_val < cur:
            return False, None
    if "nbf" in claims and claims["nbf"] is not None:
        raw_nbf = claims["nbf"]
        if isinstance(raw_nbf, bool):
            return False, None
        try:
            nbf_val = float(raw_nbf)
        except (TypeError, ValueError):
            return False, None
        if not math.isfinite(nbf_val) or nbf_val > cur + 60.0:
            return False, None
    return True, exp_val


def _put_token_cache(token_hash: str, expires_mono: float, value: Optional[Dict[str, Any]], now_mono: float) -> None:
    """Bounded LRU+TTL insert into _TOKEN_VERIFY_CACHE (evicts expired entries before oldest)."""
    with _TOKEN_VERIFY_LOCK:
        if len(_TOKEN_VERIFY_CACHE) >= _TOKEN_VERIFY_CACHE_MAX and token_hash not in _TOKEN_VERIFY_CACHE:
            expired = [k for k, (exp, _) in _TOKEN_VERIFY_CACHE.items() if exp <= now_mono]
            for k in expired:
                _TOKEN_VERIFY_CACHE.pop(k, None)
            while len(_TOKEN_VERIFY_CACHE) >= _TOKEN_VERIFY_CACHE_MAX:
                _TOKEN_VERIFY_CACHE.popitem(last=False)
        _TOKEN_VERIFY_CACHE[token_hash] = (expires_mono, value)
        _TOKEN_VERIFY_CACHE.move_to_end(token_hash)


def verify_supabase_jwt(token: str) -> Optional[Dict[str, Any]]:
    """
    Cryptographically verify a Supabase Bearer JWT.
    1. Rejects malformed/oversized/control-char tokens, `alg: "none"`, and expired/invalid-exp JWTs immediately.
    2. For HS256 tokens when SUPABASE_JWT_SECRET is configured, validates HMAC-SHA256 locally (< 0.1ms).
    3. For asymmetric Supabase JWTs (ES256 / RS256 / EdDSA — used by modern Supabase GoTrue)
       or when SUPABASE_JWT_SECRET is unset, verifies live against GoTrue `/auth/v1/user`
       (up to 60s positive TTL cache bounded by token exp, 10s bounded negative cache on 401/403).
    Never trusts unsigned or spoofed JWT claims.
    """
    if not isinstance(token, str) or not token or len(token) > _MAX_JWT_LEN:
        return None
    if any(ord(ch) <= 32 for ch in token):
        return None
    if token.count(".") != 2:
        return None
    header_b64, payload_b64, sig_b64 = token.split(".")
    if not header_b64 or not payload_b64 or not sig_b64:
        return None
    jwt_secret = (os.getenv("SUPABASE_JWT_SECRET") or os.getenv("JWT_SECRET") or SUPABASE_JWT_SECRET).strip()
    alg = ""
    exp_preview_val: Optional[float] = None
    header_parsed = False
    payload_parsed = False
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        header_parsed = True
        if not isinstance(header, dict):
            return None
        alg = str(header.get("alg") or "").strip()
        if not alg or alg.lower() == "none":
            return None
        payload_preview = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        payload_parsed = True
        if not isinstance(payload_preview, dict):
            return None
        time_ok, exp_preview_val = _check_jwt_time_claims(payload_preview)
        if not time_ok:
            return None
    except Exception:
        # If header parsed cleanly as JSON but payload was non-dict/invalid, or if HS256 secret is configured, reject.
        # When SUPABASE_JWT_SECRET is unset and segments aren't JSON, allow mocked 3-part test tokens to hit mocked GoTrue.
        if jwt_secret or (header_parsed and payload_parsed):
            return None
        alg = ""

    if jwt_secret and alg == "HS256":
        try:
            signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
            expected_sig = hmac.new(jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
            actual_sig = _b64url_decode(sig_b64)
            if not hmac.compare_digest(expected_sig, actual_sig):
                return None
            claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
            if not isinstance(claims, dict):
                return None
            time_ok, _ = _check_jwt_time_claims(claims)
            if not time_ok:
                return None
            return claims
        except Exception:
            return None

    # Fallback / Asymmetric JWT path (ES256 / RS256 / EdDSA):
    # live verification against GoTrue /auth/v1/user (cached up to 60s)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _TOKEN_VERIFY_LOCK:
        cached = _TOKEN_VERIFY_CACHE.get(token_hash)
        if cached:
            if cached[0] > now:
                _TOKEN_VERIFY_CACHE.move_to_end(token_hash)
                return cached[1]
            _TOKEN_VERIFY_CACHE.pop(token_hash, None)
    try:
        headers = {
            "apikey": SUPABASE_PUBLISHABLE_KEY,
            "Authorization": f"Bearer {token}",
        }
        req = urllib.request.Request(f"{SUPABASE_URL}/auth/v1/user", headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                user_data = json.loads(resp.read().decode("utf-8"))
                if not isinstance(user_data, dict):
                    return None
                user_id = str(user_data.get("id") or "").strip()
                if not user_id:
                    return None
                claims = {
                    "sub": user_id,
                    "email": str(user_data.get("email") or "").strip().lower(),
                    "role": str(user_data.get("role") or "authenticated"),
                }
                pos_ttl = 60.0
                if exp_preview_val is not None:
                    pos_ttl = min(60.0, max(1.0, exp_preview_val - time.time()))
                _put_token_cache(token_hash, now + pos_ttl, claims, now)
                return claims
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            _put_token_cache(token_hash, now + 10.0, None, now)
        return None
    except Exception:
        # Never poison negative cache on transient network timeouts / 5xx outages
        return None
    _put_token_cache(token_hash, now + 10.0, None, now)
    return None


def check_supabase_health() -> Dict[str, Any]:
    if not SUPABASE_SECRET_KEY:
        return {"status": "unconfigured"}
    try:
        headers = _admin_headers()
        r = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/books?select=id&limit=1", headers=headers)
        with urllib.request.urlopen(r, timeout=8) as resp:
            return {"status": "connected", "project": "oudio-books-oci", "http_code": resp.status}
    except Exception as e:
        return {"status": "offline", "detail": str(e)}


def _admin_headers():
    headers = {"apikey": SUPABASE_SECRET_KEY, "Content-Type": "application/json"}
    if SUPABASE_SECRET_KEY.count(".") == 2:
        headers["Authorization"] = f"Bearer {SUPABASE_SECRET_KEY}"
    return headers


def get_admin_session() -> Dict[str, Any]:
    if not SUPABASE_SECRET_KEY:
        raise RuntimeError("Supabase admin access is not configured")
    headers = _admin_headers()
    body = json.dumps({"type": "magiclink", "email": ADMIN_EMAIL}).encode("utf-8")
    r1 = urllib.request.Request(f"{SUPABASE_URL}/auth/v1/admin/generate_link", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(r1, timeout=10) as resp1:
        link_data = json.loads(resp1.read().decode("utf-8"))
        h = link_data.get("hashed_token") if isinstance(link_data, dict) else None
    if not h:
        raise RuntimeError("Supabase GoTrue did not return a hashed_token")

    vbody = json.dumps({"type": "magiclink", "token_hash": h}).encode("utf-8")
    vheaders = {"apikey": SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"}
    r2 = urllib.request.Request(f"{SUPABASE_URL}/auth/v1/verify", data=vbody, headers=vheaders, method="POST")
    with urllib.request.urlopen(r2, timeout=10) as resp2:
        return json.loads(resp2.read().decode("utf-8"))


def fetch_supabase_books(limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
    if not SUPABASE_SECRET_KEY:
        raise RuntimeError("Supabase admin access is not configured")
    headers = _admin_headers()
    url = f"{SUPABASE_URL}/rest/v1/books?select=*,chapters(*)&user_id=eq.{ADMIN_USER_ID}&order=created_at.desc"
    if limit is not None:
        safe_limit = max(1, min(100, int(limit)))
        safe_offset = max(0, int(offset))
        url += f"&limit={safe_limit}&offset={safe_offset}"
    r = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(r, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, list) else []


def generate_recovery_link(email: str) -> Dict[str, Any]:
    # Triggers recovery email through GoTrue mailer so email is delivered directly to user's inbox
    clean_email = str(email or "").strip().lower()
    if not clean_email or "@" not in clean_email or any(ord(c) < 32 for c in clean_email):
        return {
            "success": False,
            "error": {"message": "A valid email address is required."},
            "email": clean_email,
        }
    body = json.dumps({"email": clean_email}).encode("utf-8")
    headers = {"apikey": SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"}
    r = urllib.request.Request(f"{SUPABASE_URL}/auth/v1/recover", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return {
                "success": True,
                "message": "Password reset link has been sent to your email.",
                "email": clean_email,
            }
    except urllib.error.HTTPError as e:
        err_msg = "Could not send password reset email."
        try:
            err_data = json.loads(e.read().decode("utf-8"))
            if isinstance(err_data, dict):
                err_msg = err_data.get("msg") or err_data.get("message") or err_msg
        except Exception:
            pass
        return {
            "success": False,
            "error": {"message": err_msg},
            "email": clean_email,
        }
    except (urllib.error.URLError, TimeoutError, OSError):
        return {
            "success": False,
            "error": {"message": "Authentication service is temporarily unreachable. Please try again shortly."},
            "email": clean_email,
        }
