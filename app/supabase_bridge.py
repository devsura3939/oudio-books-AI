# -*- coding: utf-8 -*-
import base64
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.request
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
_TOKEN_VERIFY_CACHE: Dict[str, tuple[float, Optional[Dict[str, Any]]]] = {}


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def verify_supabase_jwt(token: str) -> Optional[Dict[str, Any]]:
    """
    Cryptographically verify a Supabase Bearer JWT.
    1. Rejects malformed tokens, `alg: "none"`, and already-expired JWTs immediately.
    2. For HS256 tokens when SUPABASE_JWT_SECRET is configured, validates HMAC-SHA256 locally (< 0.1ms).
    3. For asymmetric Supabase JWTs (ES256 / RS256 / EdDSA — used by modern Supabase GoTrue)
       or when SUPABASE_JWT_SECRET is unset, verifies live against GoTrue `/auth/v1/user`
       (60s positive TTL cache, 10s bounded negative cache on 401/403).
    Never trusts unsigned or spoofed JWT claims.
    """
    if not token or token.count(".") != 2:
        return None
    header_b64, payload_b64, sig_b64 = token.split(".")
    jwt_secret = (os.getenv("SUPABASE_JWT_SECRET") or os.getenv("JWT_SECRET") or SUPABASE_JWT_SECRET).strip()
    alg = ""
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if not isinstance(header, dict):
            return None
        alg = str(header.get("alg") or "").strip()
        if not alg or alg.lower() == "none":
            return None
        payload_preview = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if isinstance(payload_preview, dict):
            exp_preview = payload_preview.get("exp")
            if exp_preview is not None and float(exp_preview) < time.time():
                return None
    except Exception:
        # When SUPABASE_JWT_SECRET is set, reject unparseable tokens strictly.
        # When unset, allow mocked 3-part test tokens to hit the mocked GoTrue verifier.
        if jwt_secret:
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
            exp = claims.get("exp")
            if exp is not None and float(exp) < time.time():
                return None
            return claims
        except Exception:
            return None

    # Fallback / Asymmetric JWT path (ES256 / RS256 / EdDSA):
    # live verification against GoTrue /auth/v1/user (cached 60s)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
    now = time.monotonic()
    with _TOKEN_VERIFY_LOCK:
        cached = _TOKEN_VERIFY_CACHE.get(token_hash)
        if cached and cached[0] > now:
            return cached[1]
    try:
        headers = {
            "apikey": SUPABASE_PUBLISHABLE_KEY,
            "Authorization": f"Bearer {token}",
        }
        req = urllib.request.Request(f"{SUPABASE_URL}/auth/v1/user", headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                user_data = json.loads(resp.read().decode("utf-8"))
                claims = {
                    "sub": user_data.get("id"),
                    "email": (user_data.get("email") or "").strip().lower(),
                    "role": user_data.get("role") or "authenticated",
                }
                with _TOKEN_VERIFY_LOCK:
                    _TOKEN_VERIFY_CACHE[token_hash] = (now + 60.0, claims)
                    if len(_TOKEN_VERIFY_CACHE) > 256:
                        _TOKEN_VERIFY_CACHE.clear()
                return claims
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            with _TOKEN_VERIFY_LOCK:
                if len(_TOKEN_VERIFY_CACHE) >= 256:
                    _TOKEN_VERIFY_CACHE.clear()
                _TOKEN_VERIFY_CACHE[token_hash] = (now + 10.0, None)
        return None
    except Exception:
        # Never poison negative cache on transient network timeouts / 5xx outages
        return None
    with _TOKEN_VERIFY_LOCK:
        if len(_TOKEN_VERIFY_CACHE) >= 256:
            _TOKEN_VERIFY_CACHE.clear()
        _TOKEN_VERIFY_CACHE[token_hash] = (now + 10.0, None)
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
        h = json.loads(resp1.read().decode("utf-8")).get("hashed_token")

    vbody = json.dumps({"type": "magiclink", "token_hash": h}).encode("utf-8")
    vheaders = {"apikey": SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"}
    r2 = urllib.request.Request(f"{SUPABASE_URL}/auth/v1/verify", data=vbody, headers=vheaders, method="POST")
    with urllib.request.urlopen(r2, timeout=10) as resp2:
        return json.loads(resp2.read().decode("utf-8"))


def fetch_supabase_books() -> List[Dict[str, Any]]:
    if not SUPABASE_SECRET_KEY:
        raise RuntimeError("Supabase admin access is not configured")
    headers = _admin_headers()
    url = f"{SUPABASE_URL}/rest/v1/books?select=*,chapters(*)&user_id=eq.{ADMIN_USER_ID}&order=created_at.desc"
    r = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(r, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def generate_recovery_link(email: str) -> Dict[str, Any]:
    # Triggers recovery email through GoTrue mailer so email is delivered directly to user's inbox
    body = json.dumps({"email": email.strip().lower()}).encode("utf-8")
    headers = {"apikey": SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"}
    r = urllib.request.Request(f"{SUPABASE_URL}/auth/v1/recover", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return {
                "success": True,
                "message": "Password reset link has been sent to your email.",
                "email": email.strip().lower()
            }
    except urllib.error.HTTPError as e:
        err_msg = "Could not send password reset email."
        try:
            err_data = json.loads(e.read().decode("utf-8"))
            err_msg = err_data.get("msg") or err_data.get("message") or err_msg
        except Exception:
            pass
        return {
            "success": False,
            "error": {"message": err_msg},
            "email": email.strip().lower()
        }
