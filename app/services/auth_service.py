"""
Authentication & Role-Based Access Control (RBAC) Service for JalSanket.
Supports two operator roles via email whitelisting:
- admin: compose alerts, preview multilingual templates, view logs, refresh feeds, dry-run previews
- superadmin: dispatch/broadcast alerts, manage subscriber directory, consent/STOP, policy & thresholds
Enforces authoritative auth-mode resolution, per-email & per-IP rate limiting,
5th-attempt OTP lockout, HMAC-SHA256 session tokens, SQLite-backed jti revocation,
and fail-closed production secret enforcement.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set

if TYPE_CHECKING:
    from app.db import Database

logger = logging.getLogger("jalsanket.auth")

OTP_TTL_SECONDS = 300
SESSION_TTL_SECONDS = 8 * 3600
MAX_OTP_ATTEMPTS = 5
RATE_WINDOW_SECONDS = 600
MAX_REQUEST_OTP_PER_WINDOW = 5
MAX_VERIFY_ATTEMPTS_PER_WINDOW = 8
DEFAULT_DEMO_ADMIN_EMAIL = "admin@jalsanket.local"


class RateLimitError(Exception):
    """Raised when per-email or per-IP auth rate limits are exceeded."""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def is_production_env() -> bool:
    """True when running in production deployment (not pytest/local dev)."""
    env_mode = os.getenv("ENVIRONMENT", "").strip().lower()
    render_flag = os.getenv("RENDER", "").strip().lower()
    return env_mode == "production" or render_flag == "true"


def is_isolated_demo_process() -> bool:
    """True only when launched via isolated demo runner (python -m app.demo)."""
    if is_production_env():
        return False
    return os.getenv("JALSANKET_ISOLATED_DEMO", "0").strip().lower() in ("1", "true", "yes")


def is_demo_mode() -> bool:
    """Explicit offline district-conclave / local demo mode. Strictly disabled in production."""
    if is_production_env():
        return False
    return is_isolated_demo_process() or (
        os.getenv("JALSANKET_DEMO_MODE", "false").strip().lower() in ("true", "1", "yes")
    )


def resolve_auth_mode() -> Dict[str, Any]:
    """
    Single authoritative auth-mode resolver shared by AuthService, /api/config,
    /api/admin/telemetry, and frontend UI hints.
    """
    prod = is_production_env()
    isolated_demo = is_isolated_demo_process()
    explicit_demo = is_demo_mode()
    smtp_configured = bool(os.getenv("SMTP_HOST", "").strip())
    twilio_on = os.getenv("TWILIO_ENABLED", "false").strip().lower() in ("true", "1", "yes")
    msg91_on = os.getenv("MSG91_ENABLED", "false").strip().lower() in ("true", "1", "yes")
    live_sms_armed = twilio_on or msg91_on
    allow_dev_console = os.getenv("ALLOW_DEV_CONSOLE_OTP", "false").strip().lower() in ("true", "1", "yes")

    if prod:
        mode = "production_smtp" if smtp_configured else "production_fail_closed"
        static_otp_enabled = False
    elif isolated_demo or explicit_demo:
        mode = "isolated_demo" if isolated_demo else "explicit_demo"
        static_otp_enabled = not live_sms_armed
    elif smtp_configured:
        mode = "smtp"
        static_otp_enabled = False
    elif live_sms_armed:
        mode = "live_sms_no_smtp"
        static_otp_enabled = False
    else:
        mode = "local_simulated"
        static_otp_enabled = True

    return {
        "mode": mode,
        "is_production": prod,
        "isolated_demo": isolated_demo,
        "explicit_demo": explicit_demo,
        "smtp_configured": smtp_configured,
        "live_sms_armed": live_sms_armed,
        "static_otp_enabled": static_otp_enabled,
        "allow_dev_console_otp": allow_dev_console,
        "designated_demo_admin": DEFAULT_DEMO_ADMIN_EMAIL,
    }


class AuthService:
    """Manages email whitelist RBAC, rate-limited OTP challenges, and signed operator sessions."""

    def __init__(self, db: Optional["Database"] = None) -> None:
        self.db = db
        self._lock = threading.RLock()
        env_secret = os.getenv("AUTH_SECRET_KEY", "").strip()
        self._ephemeral_secret_in_use = False
        if not env_secret or env_secret == "change-me-to-a-long-random-secret":
            if is_production_env():
                raise RuntimeError(
                    "AUTH_SECRET_KEY must be set to a strong random value in production."
                )
            logger.warning(
                "AUTH_SECRET_KEY is not set or uses default placeholder; "
                "using ephemeral per-process secret for local session signing."
            )
            env_secret = secrets.token_hex(32)
            self._ephemeral_secret_in_use = True
        self._secret = env_secret.encode("utf-8")
        self._otp_challenges: Dict[str, Dict[str, Any]] = {}
        self._rate_buckets: Dict[str, List[float]] = defaultdict(list)
        self._revoked_jtis: Dict[str, float] = {}

    @staticmethod
    def _parse_email_list(raw: str) -> Set[str]:
        return {e.strip().lower() for e in raw.split(",") if e.strip() and "@" in e}

    @classmethod
    def get_superadmin_whitelist(cls) -> Set[str]:
        return cls._parse_email_list(os.getenv("SUPERADMIN_WHITELIST_EMAILS", ""))

    @classmethod
    def get_whitelist(cls) -> Set[str]:
        raw_admins = os.getenv("ADMIN_WHITELIST_EMAILS", DEFAULT_DEMO_ADMIN_EMAIL)
        admins = cls._parse_email_list(raw_admins)
        supers = cls.get_superadmin_whitelist()
        combined = admins | supers
        if combined:
            return combined
        if is_production_env():
            return set()
        return {DEFAULT_DEMO_ADMIN_EMAIL}

    @classmethod
    def get_role_for_email(cls, email: str) -> Optional[str]:
        normalized = email.strip().lower()
        if not normalized or "@" not in normalized:
            return None
        if normalized in cls.get_superadmin_whitelist():
            return "superadmin"
        raw_admins = os.getenv("ADMIN_WHITELIST_EMAILS", DEFAULT_DEMO_ADMIN_EMAIL)
        admins = cls._parse_email_list(raw_admins)
        if not admins and not is_production_env() and not cls.get_superadmin_whitelist():
            admins = {DEFAULT_DEMO_ADMIN_EMAIL}
        if normalized in admins:
            return "admin"
        return None

    def is_whitelisted(self, email: str) -> bool:
        return self.get_role_for_email(email) is not None

    @staticmethod
    def _is_live_sms_armed() -> bool:
        twilio_on = os.getenv("TWILIO_ENABLED", "false").strip().lower() in ("true", "1", "yes")
        msg91_on = os.getenv("MSG91_ENABLED", "false").strip().lower() in ("true", "1", "yes")
        return twilio_on or msg91_on

    @classmethod
    def capabilities_for_role(cls, role: str) -> Dict[str, bool]:
        """Server-authoritative capability flags for frontend UI and diagnostics."""
        is_admin = role in ("admin", "superadmin")
        is_super = role == "superadmin"
        return {
            "view_public": True,
            "refresh_feeds": is_admin,
            "create_drafts": is_admin,
            "approve_drafts": is_admin,
            "broadcast_preview": is_admin,
            "submit_pilot_feedback": is_admin,
            "view_telemetry": is_admin,
            "manage_advisories": is_admin,
            "verify_cwc_snapshots": is_admin,
            "import_observed_csv": is_admin,
            "manage_subscribers": is_super,
            "manage_consent": is_super,
            "manage_policies": is_super,
            "manage_thresholds": is_super,
            "manage_templates": is_super,
            "ingest_cap": is_super,
            "dispatch_alerts": is_super,
            "purge_simulated_logs": is_super,
            "export_audit_pii": is_super,
        }

    def _check_rate_limit(self, key: str, limit: int, window: int = RATE_WINDOW_SECONDS) -> None:
        now = time.time()
        with self._lock:
            hits = [ts for ts in self._rate_buckets[key] if (now - ts) < window]
            if len(hits) >= limit:
                self._rate_buckets[key] = hits
                raise RateLimitError("Too many authentication requests. Please wait before trying again.")
            hits.append(now)
            self._rate_buckets[key] = hits

    def reset_rate_limits(self) -> None:
        with self._lock:
            self._rate_buckets.clear()

    def _hash_otp(self, email: str, otp: str, salt: str) -> str:
        msg = f"{email}:{otp}:{salt}".encode("utf-8")
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def _send_otp_email(self, email: str, otp: str) -> bool:
        smtp_host = os.getenv("SMTP_HOST", "").strip()
        smtp_port = int(os.getenv("SMTP_PORT", "587") or 587)
        smtp_user = os.getenv("SMTP_USER", "").strip()
        smtp_pass = os.getenv("SMTP_PASSWORD", "").strip()
        smtp_from = os.getenv("SMTP_FROM", smtp_user or "noreply@jalsanket.local").strip()

        if not smtp_host:
            return False

        msg = EmailMessage()
        msg["Subject"] = "JalSanket Operator Login Verification Code"
        msg["From"] = smtp_from
        msg["To"] = email
        msg.set_content(
            f"Your JalSanket Operator verification code is: {otp}\n\n"
            "This code expires in 5 minutes. Do not share it.\n"
            "Prototype for demonstration. Not an official government warning."
        )

        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.starttls()
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return True

    def request_otp(self, email: str, client_ip: str = "local") -> Dict[str, Any]:
        normalized = email.strip().lower()
        self._check_rate_limit(f"req_ip:{client_ip}", MAX_REQUEST_OTP_PER_WINDOW)
        self._check_rate_limit(f"req_email:{normalized}", MAX_REQUEST_OTP_PER_WINDOW)

        role = self.get_role_for_email(normalized)
        if not role:
            logger.warning("Rejected login attempt from non-whitelisted email")
            raise PermissionError("Email address is not on the authorized operator whitelist.")

        auth_mode = resolve_auth_mode()
        explicit_demo = auth_mode["explicit_demo"]
        smtp_host = "" if explicit_demo else os.getenv("SMTP_HOST", "").strip()

        raw_demo_otp = os.getenv(
            "DEMO_STATIC_OTP", "123456" if explicit_demo else "000000"
        ).strip()
        demo_otp = raw_demo_otp if (len(raw_demo_otp) == 6 and raw_demo_otp.isdigit()) else "000000"

        use_static_otp = False
        if (
            not auth_mode["is_production"]
            and not smtp_host
            and not auth_mode["live_sms_armed"]
        ):
            if explicit_demo:
                use_static_otp = True
            elif normalized == DEFAULT_DEMO_ADMIN_EMAIL and role == "admin":
                # Zero-config local simulated default applies ONLY to designated demo admin
                use_static_otp = True

        otp = demo_otp if use_static_otp else f"{secrets.randbelow(1_000_000):06d}"
        salt = secrets.token_hex(8)
        with self._lock:
            self._otp_challenges[normalized] = {
                "hash": self._hash_otp(normalized, otp, salt),
                "salt": salt,
                "role": role,
                "expires_at": time.time() + OTP_TTL_SECONDS,
                "attempts": 0,
            }

        smtp_sent = False
        try:
            smtp_sent = False if explicit_demo else self._send_otp_email(normalized, otp)
        except Exception as exc:
            with self._lock:
                self._otp_challenges.pop(normalized, None)
            logger.error("SMTP delivery failed: %s", type(exc).__name__)
            raise RuntimeError("Failed to send verification email via SMTP.") from exc

        if smtp_sent:
            logger.info("Sent operator login OTP via SMTP")
            return {
                "sent": True,
                "email": normalized,
                "role": role,
                "delivery": "smtp_email",
                "expires_in_seconds": OTP_TTL_SECONDS,
                "message": f"6-digit verification code emailed to {normalized}.",
            }

        if auth_mode["is_production"] and not auth_mode["allow_dev_console_otp"]:
            with self._lock:
                self._otp_challenges.pop(normalized, None)
            raise RuntimeError(
                "SMTP_HOST is not configured in production; cannot deliver operator OTP safely."
            )

        if auth_mode["live_sms_armed"] and not smtp_host and not auth_mode["allow_dev_console_otp"]:
            with self._lock:
                self._otp_challenges.pop(normalized, None)
            raise RuntimeError(
                "Live SMS is armed without SMTP_HOST; secure OTP delivery is unavailable."
            )

        if explicit_demo:
            logger.info("[DEMO MODE] Fixed offline OTP activated for %s", normalized)
            return {
                "sent": True,
                "email": normalized,
                "role": role,
                "delivery": "demo_on_screen",
                "demo_otp": otp,
                "expires_in_seconds": OTP_TTL_SECONDS,
                "message": f"Offline demo mode: enter demo code {otp}.",
            }

        logger.warning(
            "[DEV CONSOLE OTP] SMTP_HOST not configured. Operator code for %s: %s (valid 5 min)",
            normalized,
            otp,
        )
        return {
            "sent": True,
            "email": normalized,
            "role": role,
            "delivery": "server_console",
            "expires_in_seconds": OTP_TTL_SECONDS,
            "message": "SMTP not configured. Check the local server logs for your 6-digit verification code.",
        }

    def verify_otp(self, email: str, otp: str, client_ip: str = "local") -> Dict[str, Any]:
        normalized = email.strip().lower()
        self._check_rate_limit(f"ver_ip:{client_ip}", MAX_VERIFY_ATTEMPTS_PER_WINDOW)
        self._check_rate_limit(f"ver_email:{normalized}", MAX_VERIFY_ATTEMPTS_PER_WINDOW)

        role = self.get_role_for_email(normalized)
        if not role:
            raise PermissionError("Email address is not on the authorized operator whitelist.")

        with self._lock:
            challenge = self._otp_challenges.get(normalized)
            if not challenge:
                raise ValueError("No active verification challenge found. Request a new code.")

            if time.time() > challenge["expires_at"]:
                self._otp_challenges.pop(normalized, None)
                raise ValueError("Verification code expired. Please request a new code.")

            if challenge["attempts"] >= MAX_OTP_ATTEMPTS:
                self._otp_challenges.pop(normalized, None)
                raise PermissionError("Too many invalid attempts. Request a new code.")

            challenge["attempts"] += 1
            expected_hash = challenge["hash"]
            actual_hash = self._hash_otp(normalized, otp.strip(), challenge["salt"])
            if not hmac.compare_digest(expected_hash, actual_hash):
                if challenge["attempts"] >= MAX_OTP_ATTEMPTS:
                    self._otp_challenges.pop(normalized, None)
                    raise ValueError("Invalid verification code. Too many invalid attempts; request a new code.")
                raise ValueError("Invalid verification code.")

            self._otp_challenges.pop(normalized, None)

        token = self.create_session_token(normalized, role=role)
        csrf_token = secrets.token_urlsafe(24)
        logger.info("Operator authenticated with role=%s", role)
        return {
            "authenticated": True,
            "email": normalized,
            "role": role,
            "capabilities": self.capabilities_for_role(role),
            "token": token,
            "csrf_token": csrf_token,
            "expires_in_seconds": SESSION_TTL_SECONDS,
        }

    def create_session_token(self, email: str, role: str = "admin") -> str:
        if role not in ("admin", "superadmin"):
            raise ValueError("Invalid operator role")
        payload = {
            "email": email.strip().lower(),
            "role": role,
            "jti": secrets.token_hex(16),
            "iat": int(time.time()),
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }
        payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        sig = hmac.new(self._secret, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return f"{payload_b64}.{_b64url_encode(sig)}"

    def _decode_verified_payload(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        if not token or "." not in token:
            return None
        try:
            payload_b64, sig_b64 = token.split(".", 1)
            expected_sig = hmac.new(
                self._secret, payload_b64.encode("ascii"), hashlib.sha256
            ).digest()
            actual_sig = _b64url_decode(sig_b64)
            if not hmac.compare_digest(expected_sig, actual_sig):
                return None
            payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
            if not isinstance(payload, dict):
                return None
            return payload
        except Exception:
            return None

    def _is_jti_revoked(self, jti: str) -> bool:
        now = time.time()
        with self._lock:
            exp = self._revoked_jtis.get(jti)
            if exp is not None:
                if exp > now:
                    return True
                self._revoked_jtis.pop(jti, None)
        if self.db is not None:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT expires_at FROM revoked_sessions WHERE jti=?", (jti,)
                ).fetchone()
                if row:
                    if float(row["expires_at"]) > now:
                        with self._lock:
                            self._revoked_jtis[jti] = float(row["expires_at"])
                        return True
                    conn.execute("DELETE FROM revoked_sessions WHERE jti=?", (jti,))
        return False

    def revoke_token(self, token: Optional[str]) -> None:
        """Verify token signature first, then persist jti revocation."""
        payload = self._decode_verified_payload(token)
        if not payload:
            return
        jti = str(payload.get("jti", "")).strip()
        if not jti:
            return
        try:
            exp = int(float(payload.get("exp", time.time() + SESSION_TTL_SECONDS)))
        except (TypeError, ValueError):
            exp = int(time.time() + SESSION_TTL_SECONDS)

        now = int(time.time())
        with self._lock:
            self._revoked_jtis[jti] = float(exp)
            self._revoked_jtis = {k: v for k, v in self._revoked_jtis.items() if v > now}
        if self.db is not None:
            with self.db.connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO revoked_sessions(jti, expires_at, revoked_at_utc) VALUES (?,?,?)",
                    (jti, exp, datetime.now(timezone.utc).isoformat()),
                )
                conn.execute("DELETE FROM revoked_sessions WHERE expires_at <= ?", (now,))

    def revoked_count(self) -> int:
        now = int(time.time())
        if self.db is not None:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) FROM revoked_sessions WHERE expires_at > ?", (now,)
                ).fetchone()
                return int(row[0]) if row else 0
        with self._lock:
            return sum(1 for v in self._revoked_jtis.values() if v > now)

    def verify_token(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        payload = self._decode_verified_payload(token)
        if not payload:
            return None
        try:
            exp = float(payload.get("exp", 0))
            if time.time() > exp:
                return None
            jti = str(payload.get("jti", "")).strip()
            if not jti or self._is_jti_revoked(jti):
                return None
            email = str(payload.get("email", "")).strip().lower()
            allowed_role = self.get_role_for_email(email)
            if not allowed_role:
                return None
            # Reject missing or malformed role claims; require reauth on any role change (promotion or demotion)
            token_role = payload.get("role")
            if not isinstance(token_role, str) or token_role not in ("admin", "superadmin"):
                return None
            if token_role != allowed_role:
                return None
            return {
                "email": email,
                "role": allowed_role,
                "jti": jti,
                "exp": payload.get("exp"),
            }
        except Exception:
            return None
