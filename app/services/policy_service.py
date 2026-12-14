"""
Configurable Alert Policy Engine & Human-in-the-Loop Approval Gate (Phase 2).
No automatic public alert sends: system drafts, humans preview all required languages
and approve (2 distinct approvers required for Warning/Danger by default).
Every state change appends to an immutable SQLite approval_audit_log table.
"""

import csv
import hashlib
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.db import Database
from app.services.subscriber_service import SubscriberService

DEFAULT_POLICY: Dict[str, Any] = {
    "approvers_required": {"watch": 1, "warning": 2, "danger": 2},
    "cooldown_hours": 6,
    "dedupe_window_hours": 6,
    "auto_expire_hours": 12,
    "escalation_minutes": 60,
    "require_all_lang_previews": True,
    "required_languages": ["en", "bn", "hi", "bho", "mai"],
    "daily_cap": 50,
    "dispatch_roles": ["superadmin"],
}


class PolicyService:
    """Manages versioned alert policies, draft approvals, cooldown/dedupe & immutable audit logs."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db
        self._ensure_default_policy()

    def _get_db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    def _ensure_default_policy(self) -> None:
        db = self._get_db()
        with db.connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM alert_policies").fetchone()[0]
            if cnt == 0:
                conn.execute(
                    "INSERT INTO alert_policies (policy_json, updated_by, updated_at, note) VALUES (?, ?, ?, ?)",
                    (
                        json.dumps(DEFAULT_POLICY),
                        "system_default",
                        datetime.now(timezone.utc).isoformat(),
                        "Initial human-in-the-loop v3 alert policy",
                    ),
                )

    def get_current_policy(self) -> Dict[str, Any]:
        db = self._get_db()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM alert_policies ORDER BY version DESC LIMIT 1").fetchone()
        if not row:
            return {"version": 0, **DEFAULT_POLICY}
        data = json.loads(row["policy_json"])
        return {
            "version": int(row["version"]),
            "updated_by": row["updated_by"],
            "updated_at": row["updated_at"],
            "note": row["note"],
            **data,
        }

    def update_policy(self, policy_update: Dict[str, Any], updated_by: str, note: Optional[str] = None) -> Dict[str, Any]:
        current = self.get_current_policy()
        merged = {k: policy_update.get(k, current.get(k, DEFAULT_POLICY[k])) for k in DEFAULT_POLICY}
        required = merged["approvers_required"]
        if (not isinstance(required, dict) or set(required) != {"watch", "warning", "danger"}
                or any(type(n) is not int or n not in (1, 2) for n in required.values())):
            raise ValueError("Specify one or two approvers for each severity")
        if not merged["require_all_lang_previews"] or merged["required_languages"] != DEFAULT_POLICY["required_languages"]:
            raise ValueError("All language previews are mandatory")
        if not merged["dispatch_roles"] or not set(merged["dispatch_roles"]) <= {"admin", "superadmin"}:
            raise ValueError("Invalid dispatch roles")
        for key in ("daily_cap", "escalation_minutes", "cooldown_hours", "dedupe_window_hours", "auto_expire_hours"):
            if type(merged[key]) is not int or merged[key] < (0 if key in ("cooldown_hours", "dedupe_window_hours") else 1):
                raise ValueError(f"Invalid {key}")
        now_utc = datetime.now(timezone.utc).isoformat()
        db = self._get_db()
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO alert_policies (policy_json, updated_by, updated_at, note) VALUES (?, ?, ?, ?)",
                (json.dumps(merged), updated_by, now_utc, note or "Superadmin policy update"),
            )
            self._append_audit(conn, "policy", updated_by, "superadmin", "POLICY", note or "Policy change", merged)
        return self.get_current_policy()

    def _append_audit(
        self,
        conn: Any,
        draft_id: str,
        actor_email: str,
        actor_role: str,
        action: str,
        reason: str,
        sources_snapshot: Optional[Dict[str, Any]] = None,
        at: Optional[datetime] = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO approval_audit_log
            (timestamp_utc, draft_id, actor_email, actor_role, action, reason, sources_snapshot_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (at or datetime.now(timezone.utc)).isoformat(),
                draft_id,
                actor_email,
                actor_role,
                action,
                reason,
                json.dumps(sources_snapshot or {}, ensure_ascii=False),
            ),
        )

    def create_draft(
        self,
        station_id: str,
        village: str,
        river: str,
        level: str,
        window_str: str,
        rendered_by_lang: Dict[str, str],
        previews_viewed: List[str],
        created_by: str,
        actor_role: str,
        sources_snapshot: Optional[Dict[str, Any]] = None,
        now_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        policy = self.get_current_policy()
        if actor_role not in ("admin", "superadmin"):
            raise ValueError("Operator role required")
        village = " ".join(village.split())
        if not village or any(not rendered_by_lang.get(lang, "").strip() for lang in DEFAULT_POLICY["required_languages"]):
            raise ValueError("Village and all translations required")
        lvl = level.strip().lower()
        if lvl not in ("watch", "warning", "danger"):
            raise ValueError("level must be watch, warning, or danger")

        if policy.get("require_all_lang_previews"):
            req_langs = set(policy.get("required_languages", ["en", "bn", "hi", "bho", "mai"]))
            missing = sorted(req_langs - set(previews_viewed))
            if missing:
                raise ValueError(f"Mandatory preview missing for languages: {', '.join(missing)}")

        now_dt = now_override or datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        expires_iso = (now_dt + timedelta(hours=int(policy.get("auto_expire_hours", 12)))).isoformat()
        dedupe_key = f"{station_id}::{village.lower()}::{lvl}"
        approvals_needed = int((policy.get("approvers_required") or {}).get(lvl, 1))

        db = self._get_db()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Enforce dedupe window across active or recent drafts + cooldown after dispatches
            dedupe_cutoff = (now_dt - timedelta(hours=int(policy.get("dedupe_window_hours", 6)))).isoformat()
            existing = conn.execute(
                """
                SELECT draft_id, status FROM alert_drafts
                WHERE dedupe_key = ? AND created_at >= ? AND status IN ('PENDING_APPROVAL', 'APPROVED', 'DISPATCHED')
                """,
                (dedupe_key, dedupe_cutoff),
            ).fetchone()
            if existing:
                raise ValueError(
                    f"Cooldown / deduplication active for {village} ({lvl}): existing draft {existing['draft_id']} ({existing['status']})."
                )

            self._check_limits(conn, policy, station_id, village, now_dt)

            draft_id = f"DRF-{uuid.uuid4().hex[:10].upper()}"
            conn.execute(
                """
                INSERT INTO alert_drafts
                (draft_id, station_id, village, river, level, window_str, rendered_by_lang_json,
                 previews_viewed_json, status, approvals_required, approvers_json,
                 created_by, created_at, expires_at, escalated, dedupe_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft_id, station_id, village, river, lvl, window_str,
                    json.dumps(rendered_by_lang, ensure_ascii=False),
                    json.dumps(sorted(set(previews_viewed))),
                    "PENDING_APPROVAL", approvals_needed, "[]",
                    created_by, now_iso, expires_iso, 0, dedupe_key,
                ),
            )
            self._append_audit(
                conn, draft_id, created_by, actor_role, "CREATE_DRAFT",
                f"Draft created for {village} ({lvl}), requires {approvals_needed} approver(s)",
                {"sources": sources_snapshot or {}, "policy_version": policy["version"]},
            )
        return self.get_draft(draft_id)  # type: ignore[return-value]

    def approve_draft(
        self,
        draft_id: str,
        approver_email: str,
        approver_role: str,
        reason: str = "Verified forecast sources & local readiness copy",
        now_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        now_dt = now_override or datetime.now(timezone.utc)
        db = self._get_db()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM alert_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
            if not row:
                raise KeyError(f"Draft {draft_id} not found")
            if approver_role not in ("admin", "superadmin") or not approver_email.strip():
                raise ValueError("Operator role required")
            if row["status"] != "PENDING_APPROVAL":
                raise ValueError(f"Draft {draft_id} cannot be approved in status {row['status']}")
            if now_dt.isoformat() >= row["expires_at"]:
                conn.execute("UPDATE alert_drafts SET status = 'EXPIRED' WHERE draft_id = ?", (draft_id,))
                self._append_audit(conn, draft_id, approver_email, approver_role, "EXPIRE", "Auto-expired past TTL")
                conn.commit()
                raise ValueError(f"Draft {draft_id} auto-expired at {row['expires_at']}")

            norm_creator = str(row["created_by"] or "").strip().lower()
            approvers: List[str] = json.loads(row["approvers_json"] or "[]")
            norm_email = approver_email.strip().lower()
            if norm_creator and norm_email == norm_creator:
                raise ValueError("Dual-control violation: draft creator cannot approve their own draft.")
            if norm_email in approvers:
                raise ValueError("Distinct operator required: you have already approved this draft.")
            approvers.append(norm_email)

            needed = int(row["approvals_required"])
            new_status = "APPROVED" if len(approvers) >= needed else "PENDING_APPROVAL"
            conn.execute(
                "UPDATE alert_drafts SET approvers_json = ?, status = ? WHERE draft_id = ?",
                (json.dumps(approvers), new_status, draft_id),
            )
            self._append_audit(
                conn, draft_id, norm_email, approver_role, "APPROVE",
                f"{reason} ({len(approvers)}/{needed})",
            )
        return self.get_draft(draft_id)  # type: ignore[return-value]

    @staticmethod
    def _check_limits(
        conn: Any, policy: dict, station_id: str, village: str, now: datetime, recipient_count: int = 1
    ) -> None:
        today_prefix = now.date().isoformat()
        dispatch_events = conn.execute(
            "SELECT count(*) FROM approval_audit_log WHERE action='DISPATCH' AND timestamp_utc >= ?",
            (today_prefix,),
        ).fetchone()[0]
        batch_rows = conn.execute(
            "SELECT COALESCE(SUM(requested_count), 0) FROM dispatch_batches WHERE status IN ('pending','processing','simulated','delivered','partially_completed') AND created_at_utc >= ?",
            (today_prefix,),
        ).fetchone()[0]
        used_today = max(int(dispatch_events), int(batch_rows))
        if used_today + max(1, int(recipient_count)) > int(policy["daily_cap"]):
            raise ValueError("Policy daily_cap reached for requested recipient count")
        cutoff = (now - timedelta(hours=policy["cooldown_hours"])).isoformat()
        if conn.execute(
            "SELECT 1 FROM approval_audit_log a JOIN alert_drafts d USING(draft_id) "
            "WHERE a.action='DISPATCH' AND a.timestamp_utc > ? AND d.station_id=? AND d.village=? COLLATE NOCASE",
            (cutoff, station_id, village),
        ).fetchone():
            raise ValueError("Village cooldown active")

    def record_governance_event(
        self,
        draft_id: str,
        actor_email: str,
        actor_role: str,
        action: str,
        reason: str,
        sources_snapshot: Optional[Dict[str, Any]] = None,
    ) -> None:
        db = self._get_db()
        with db.connect() as conn:
            self._append_audit(
                conn,
                draft_id=draft_id,
                actor_email=actor_email,
                actor_role=actor_role,
                action=action,
                reason=reason,
                sources_snapshot=sources_snapshot,
            )

    def authorize_multi_station_batch(
        self,
        draft_ids: List[str],
        required_scopes: List[tuple[str, str, str]],
        actor_email: str,
        actor_role: str,
        recipient_count: int,
        reason: str,
        idempotency_key: Optional[str] = None,
        now_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Bind multi-station broadcast strictly to approved immutable drafts covering every (station, village, level)."""
        now = now_override or datetime.now(timezone.utc)
        if not draft_ids:
            raise ValueError("Governed multi-station dispatch requires approved draft_ids covering target scopes.")
        if not required_scopes:
            raise ValueError("No eligible target scopes to dispatch.")

        scope_canonical = json.dumps(sorted(set(required_scopes)), sort_keys=True)
        scope_hash = hashlib.sha256(f"{scope_canonical}|{','.join(sorted(set(draft_ids)))}".encode("utf-8")).hexdigest()
        batch_id = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else f"BATCH-{uuid.uuid4().hex[:10].upper()}"

        db = self._get_db()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing_batch = conn.execute(
                "SELECT * FROM dispatch_batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()
            if existing_batch:
                if existing_batch["scope_hash"] != scope_hash:
                    raise ValueError("Idempotency conflict: batch_id already used for a different targeting scope.")
                return dict(existing_batch)

            policy_row = conn.execute(
                "SELECT version, policy_json FROM alert_policies ORDER BY version DESC LIMIT 1"
            ).fetchone()
            policy = json.loads(policy_row["policy_json"])
            if actor_role not in policy.get("dispatch_roles", ["superadmin"]):
                raise PermissionError("Role cannot dispatch governed alerts")

            placeholders = ",".join("?" for _ in draft_ids)
            drafts = conn.execute(
                f"SELECT * FROM alert_drafts WHERE draft_id IN ({placeholders})", tuple(draft_ids)
            ).fetchall()
            if len(drafts) != len(set(draft_ids)):
                raise KeyError("One or more draft_ids were not found")

            approved_scopes: set[tuple[str, str, str]] = set()
            draft_map: Dict[str, Dict[str, Any]] = {}
            for d in drafts:
                if d["status"] != "APPROVED":
                    raise ValueError(f"Draft {d['draft_id']} is {d['status']}, must be APPROVED")
                if now.isoformat() >= d["expires_at"]:
                    raise ValueError(f"Draft {d['draft_id']} has expired")
                approvers = set(json.loads(d["approvers_json"] or "[]"))
                if len(approvers) < int(policy["approvers_required"][d["level"]]):
                    raise ValueError(f"Draft {d['draft_id']} no longer meets current approval policy")
                self._check_limits(conn, policy, d["station_id"], d["village"], now, recipient_count=recipient_count)
                scope = (d["station_id"], d["village"].strip().lower(), d["level"].strip().lower())
                approved_scopes.add(scope)
                draft_map[f"{scope[0]}::{scope[1]}::{scope[2]}"] = dict(d)

            missing = [s for s in required_scopes if (s[0], s[1].strip().lower(), s[2].strip().lower()) not in approved_scopes]
            if missing:
                raise ValueError(f"Unapproved scope(s) in multi-station dispatch: {missing[:3]}")

            conn.execute(
                """
                INSERT INTO dispatch_batches
                (batch_id, scope_hash, status, requested_count, delivered_count, failed_count, created_by, created_at_utc, metadata_json)
                VALUES (?, ?, 'processing', ?, 0, 0, ?, ?, ?)
                """,
                (
                    batch_id,
                    scope_hash,
                    int(recipient_count),
                    actor_email,
                    now.isoformat(),
                    json.dumps({"draft_ids": list(draft_ids), "policy_version": int(policy_row["version"])}),
                ),
            )
            for d in drafts:
                conn.execute("UPDATE alert_drafts SET status = 'DISPATCHED' WHERE draft_id = ?", (d["draft_id"],))
                self._append_audit(
                    conn,
                    d["draft_id"],
                    actor_email,
                    actor_role,
                    "DISPATCH",
                    f"{reason} [batch={batch_id}]",
                    at=now,
                )
        return {"batch_id": batch_id, "status": "processing", "draft_map": draft_map}

    def finalize_dispatch_batch(
        self, batch_id: str, delivered_count: int, failed_count: int, simulated: bool
    ) -> str:
        if delivered_count > 0 and failed_count > 0:
            final_status = "partially_completed"
        elif failed_count > 0 and delivered_count == 0:
            final_status = "failed"
        elif simulated:
            final_status = "simulated"
        else:
            final_status = "delivered"

        db = self._get_db()
        with db.connect() as conn:
            conn.execute(
                """
                UPDATE dispatch_batches
                SET status = ?, delivered_count = ?, failed_count = ?
                WHERE batch_id = ?
                """,
                (final_status, int(delivered_count), int(failed_count), batch_id),
            )
        return final_status

    def mark_dispatched(self, draft_id: str, actor_email: str, actor_role: str, reason: str,
                        now_override: Optional[datetime] = None, dry_run: bool = False) -> Dict[str, Any]:
        now = now_override or datetime.now(timezone.utc)
        db = self._get_db()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM alert_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
            if not row:
                raise KeyError(f"Draft {draft_id} not found")
            if row["status"] != "APPROVED":
                raise ValueError(f"Human-in-the-loop violation: draft {draft_id} status is {row['status']}, must be APPROVED")
            policy = json.loads(conn.execute("SELECT policy_json FROM alert_policies ORDER BY version DESC LIMIT 1").fetchone()[0])
            if actor_role not in policy.get("dispatch_roles", ["superadmin"]):
                raise ValueError("Role cannot dispatch")
            if now.isoformat() >= row["expires_at"]:
                raise ValueError("Draft expired")
            if len(set(json.loads(row["approvers_json"]))) < policy["approvers_required"][row["level"]]:
                raise ValueError("Approval policy changed. Create a new draft.")
            if not dry_run:
                self._check_limits(conn, policy, row["station_id"], row["village"], now)
                conn.execute("UPDATE alert_drafts SET status = 'DISPATCHED' WHERE draft_id = ?", (draft_id,))
            self._append_audit(conn, draft_id, actor_email, actor_role, "DRY_RUN" if dry_run else "DISPATCH", reason, at=now)
        return self.get_draft(draft_id)  # type: ignore[return-value]

    def run_maintenance(self, now_override: Optional[datetime] = None) -> Dict[str, int]:
        """Auto-expire stale drafts and escalate unapproved drafts older than escalation_minutes."""
        policy = self.get_current_policy()
        now_dt = now_override or datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        esc_cutoff = (now_dt - timedelta(minutes=int(policy.get("escalation_minutes", 60)))).isoformat()
        expired = 0
        escalated = 0
        db = self._get_db()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            exp_rows = conn.execute(
                "SELECT draft_id FROM alert_drafts WHERE status IN ('PENDING_APPROVAL', 'APPROVED') AND expires_at <= ?",
                (now_iso,),
            ).fetchall()
            for r in exp_rows:
                conn.execute("UPDATE alert_drafts SET status = 'EXPIRED' WHERE draft_id = ?", (r["draft_id"],))
                self._append_audit(conn, r["draft_id"], "system_scheduler", "system", "EXPIRE", "Auto-expired past TTL")
                expired += 1

            esc_rows = conn.execute(
                "SELECT draft_id FROM alert_drafts WHERE status = 'PENDING_APPROVAL' AND escalated = 0 AND created_at <= ?",
                (esc_cutoff,),
            ).fetchall()
            for r in esc_rows:
                conn.execute("UPDATE alert_drafts SET escalated = 1 WHERE draft_id = ?", (r["draft_id"],))
                self._append_audit(conn, r["draft_id"], "system_scheduler", "system", "ESCALATE", "Escalated unapproved pending draft")
                escalated += 1
        return {"expired": expired, "escalated": escalated}

    def get_draft(self, draft_id: str) -> Optional[Dict[str, Any]]:
        db = self._get_db()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM alert_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["rendered_by_lang"] = json.loads(d.pop("rendered_by_lang_json"))
        d["previews_viewed"] = json.loads(d.pop("previews_viewed_json"))
        d["approvers"] = json.loads(d.pop("approvers_json"))
        d["escalated"] = bool(d["escalated"])
        return d

    def list_drafts(self, limit: int = 40) -> List[Dict[str, Any]]:
        db = self._get_db()
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT d.*, a.sources_snapshot_json FROM alert_drafts d LEFT JOIN approval_audit_log a "
                "ON a.draft_id=d.draft_id AND a.action='CREATE_DRAFT' ORDER BY d.created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["sources"] = json.loads(d.pop("sources_snapshot_json") or "{}")
            d["rendered_by_lang"] = json.loads(d.pop("rendered_by_lang_json"))
            d["previews_viewed"] = json.loads(d.pop("previews_viewed_json"))
            d["approvers"] = json.loads(d.pop("approvers_json"))
            d["escalated"] = bool(d["escalated"])
            out.append(d)
        return out

    def list_audit_log(self, limit: int = 100) -> List[Dict[str, Any]]:
        db = self._get_db()
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM approval_audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def export_audit_csv(self) -> str:
        rows = self.list_audit_log(limit=2000)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["id", "timestamp_utc", "draft_id", "actor_email", "actor_role", "action", "reason", "sources_snapshot_json"])
        for r in rows:
            writer.writerow([
                r["id"],
                r["timestamp_utc"],
                r["draft_id"],
                SubscriberService._csv_safe_cell(r["actor_email"]),
                r["actor_role"],
                r["action"],
                SubscriberService._csv_safe_cell(r.get("reason") or ""),
                r["sources_snapshot_json"],
            ])
        return buf.getvalue()
