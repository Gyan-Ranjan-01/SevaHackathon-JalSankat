# Shadow operation only

Run the web process and scheduled python -m app.refresh_snapshots with the same persistent JALSANKET_DB_PATH.
A GitHub Actions runner has its own temporary disk. Its database does not update the hosted application's history.
Check /healthz and /api/status, the issue date and each source before a drill. Never rely on a cached badge.
If a source is missing, stale or inconsistent, suspend the exercise and refer operators to the district bulletin.
Review server warnings and pending approvals. There is no external pager.
If a provider times out, stop. Reconcile the provider receipt before retrying. Do not enable live sending.

## Data protection

Treat phone numbers, consent, names and operator identifiers as personal data.
Use only test contacts until the district has approved a purpose, notice, retention schedule
and contact for rights requests. [TO VERIFY with legal advice] Determine applicable DPDP
duties, commencement dates, children’s data safeguards, processor contracts, breach notifications
and erasure exceptions with counsel using the
[MeitY rules and enforcement timeline](https://www.meity.gov.in/documents/act-and-policies/digital-personal-data-protection-rules-2025-gDOxUjMtQWa?pageTitle=Digital-Personal-Data-Protection-Rules-2025-2).

Use a new database with JALSANKET_PHONE_KEY configured before any registration.
Old rows and legacy JSON are not re-encrypted automatically. Local development without the key
stores test directory and mock log phone fields in plaintext. Never store resident data there.
Restrict database, logs, exports and backups to authorized staff. Deterministic directory
encryption reveals repeated entries. Free text and CSV exports can contain identifying data.
STOP deletes the resident entry. Delete test contacts, exports and test backups after each exercise.
Audit retention, key rotation and backup deletion need an approved procedure before field use.

## Recovery

Run python -m app.db backup --out PATH on restricted storage. Restore to a fresh path,
supply the original key separately, run PRAGMA integrity_check, verify schema and compare counts.
Start with delivery disabled. Check pending work and reconcile receipts before resuming.
For a failed migration keep the original file, stop writers and restore the last tested backup.
Record incident time in UTC, station, request ID, data age, impact, owner, containment, recovery evidence
and follow-up deadline. Exclude names and numbers.
