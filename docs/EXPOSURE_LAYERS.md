# Village assignments, CAP and historical exposure

A superadmin can submit a team-supplied UTF-8 CSV as csv_text to POST /api/villages/import.
Use the columns lgd_code,state,district,block,gram_panchayat,village,station_id,lat,lon.
Keep codes as digits. Leave both coordinates empty unless the export supplies licensed coordinates.
The operator must verify provenance. Uploading a file does not authenticate an LGD export.
The first valid row replaces starter examples for that station. Subsequent uploads upsert by code and station.
The link records the operator and UTC assignment time. It says nothing about inundation.

[NDMA publishes RSS subscription options](https://sachet.ndma.gov.in/CapFeed).
Feed payload compatibility, reuse permission and state endpoints still need confirmation.
Keep CAP_INGEST_ENABLED=false. The connector reads CAP XML, including embedded alerts, not arbitrary RSS summaries.
Operator imports are historical records only. Updates and cancellations are unsupported.
Never use these records as live warnings.

Candidate sources include Sentinel-1-derived extents and the NRSC flood hazard atlas.
Check each derived product's resolution, dates, licence, attribution and redistribution rights before adding it.
No licensed layer is bundled. GET /api/exposure/layers publishes files from data/exposure/*.geojson.
Only place approved, public historical flood polygons there. A risk atlas is not evidence of past flooding.

## Approval drill

Use POST /api/alerts/preview for en, hi, bn, bho and mai. Record all reviewed languages
in previews_viewed and the evidence in sources_snapshot on POST /api/alerts/drafts.
Operators attest to preview. The server cannot verify that a person read the text.
Use /api/alerts/drafts/{draft_id}/approve with separate operator accounts.
The dispatch endpoint simulates one message. Dry runs leave approval intact.
Run maintenance against the same persistent database to escalate pending drafts and expire old ones.
Escalation sets an operator flag. It does not page staff. The SQLite triggers block updates and deletes through ordinary SQL.
Back up the audit log separately to protect against privileged changes.
