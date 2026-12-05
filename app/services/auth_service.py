"""
Authentication & Role-Based Access Control (RBAC) Service for JalSanket.
Provides email-whitelisted operator authentication using 6-digit OTP verification
(via SMTP when configured, or server console log in local dev) and HMAC-SHA256
signed session tokens.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import time
from email.message import EmailMessage
from typing import Any, Dict, Optional, Set

logger = logging.getLogger("jalsanket.auth")

OTP_TTL_SECONDS = 300
SESSION_TTL_SECONDS = 8 * 3600
MAX_OTP_ATTEMPTS = 5


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


class AuthService:
    """Manages email whitelist validation, OTP challenges, and signed operator sessions."""

    def __init__(self) -> None:
        env_secret = os.getenv("AUTH_SECRET_KEY", "").strip()
        if not env_secret or env_secret == "change-me-to-a-long-random-secret":
            logger.warning(
                "AUTH_SECRET_KEY is not set or uses default placeholder; "
                "using ephemeral per-process secret for session signing."
            )
            env_secret = secrets.token_hex(32)
        self._secret = env_secret.encode("utf-8")
        self._otp_challenges: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def get_whitelist() -> Set[str]:
        raw = os.getenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
        parsed = {e.strip().lower() for e in raw.split(",") if e.strip()}
        return parsed or {"admin@jalsanket.local"}

    @staticmethod
    def _is_live_sms_armed() -> bool:
        twilio_on = os.getenv("TWILIO_ENABLED", "false").strip().lower() in ("true", "1", "yes")
        msg91_on = os.getenv("MSG91_ENABLED", "false").strip().lower() in ("true", "1", "yes")
        return twilio_on or msg91_on

    def is_whitelisted(self, email: str) -> bool:
        normalized = email.strip().lower()
        if not normalized or "@" not in normalized:
            return False
        return normalized in self.get_whitelist()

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

    def request_otp(self, email: str) -> Dict[str, Any]:
        normalized = email.strip().lower()
        if not self.is_whitelisted(normalized):
            logger.warning("Rejected login attempt from non-whitelisted email: %s", normalized)
            raise PermissionError("Email address is not on the authorized operator whitelist.")

        smtp_host = os.getenv("SMTP_HOST", "").strip()
        demo_otp = os.getenv("DEMO_STATIC_OTP", "000000").strip()
        if not smtp_host and not self._is_live_sms_armed() and len(demo_otp) == 6 and demo_otp.isdigit():
            otp = demo_otp
        else:
            otp = f"{secrets.randbelow(1_000_000):06d}"
        salt = secrets.token_hex(8)
        self._otp_challenges[normalized] = {
            "hash": self._hash_otp(normalized, otp, salt),
            "salt": salt,
            "expires_at": time.time() + OTP_TTL_SECONDS,
            "attempts": 0,
        }

        smtp_sent = False
        try:
            smtp_sent = self._send_otp_email(normalized, otp)
        except Exception as exc:
            logger.error("SMTP delivery failed for %s: %s", normalized, exc)
            raise RuntimeError(f"Failed to send verification email via SMTP: {exc}") from exc

        if smtp_sent:
            logger.info("Sent operator login OTP via SMTP to %s", normalized)
            return {
                "sent": True,
                "email": normalized,
                "delivery": "smtp_email",
                "expires_in_seconds": OTP_TTL_SECONDS,
                "message": f"6-digit verification code emailed to {normalized}.",
            }

        # Local dev fallback when SMTP_HOST is unconfigured: log ONLY to server console
        logger.warning(
            "[DEV CONSOLE OTP] SMTP_HOST not configured. Operator code for %s: %s (valid 5 min)",
            normalized,
            otp,
        )
        return {
            "sent": True,
            "email": normalized,
            "delivery": "server_console",
            "expires_in_seconds": OTP_TTL_SECONDS,
            "message": "SMTP not configured. Check the server terminal/logs for your 6-digit verification code.",
        }

    def verify_otp(self, email: str, otp: str) -> Dict[str, Any]:
        normalized = email.strip().lower()
        if not self.is_whitelisted(normalized):
            raise PermissionError("Email address is not on the authorized operator whitelist.")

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
            raise ValueError("Invalid verification code.")

        # Consume challenge on success
        self._otp_challenges.pop(normalized, None)
        token = self.create_session_token(normalized, role="admin")
        logger.info("Operator authenticated: %s", normalized)
        return {
            "authenticated": True,
            "email": normalized,
            "role": "admin",
            "token": token,
            "expires_in_seconds": SESSION_TTL_SECONDS,
        }

    def create_session_token(self, email: str, role: str = "admin") -> str:
        payload = {
            "email": email.strip().lower(),
            "role": role,
            "iat": int(time.time()),
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }
        payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        sig = hmac.new(self._secret, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return f"{payload_b64}.{_b64url_encode(sig)}"

    def verify_token(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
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
            if time.time() > float(payload.get("exp", 0)):
                return None
            email = str(payload.get("email", "")).lower()
            if not self.is_whitelisted(email):
                return None
            return {
                "email": email,
                "role": payload.get("role", "admin"),
                "exp": payload.get("exp"),
            }
        except Exception:
            return None
