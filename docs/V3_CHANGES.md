# JalSanket v3 · local review, 14 December 2026

**For an offline demonstration only.** No live village deployment, provider delivery, authoritative gauge validation or public warning authority is claimed. Start from the project root with python -m app.demo after installing dependencies. Open http://127.0.0.1:8000/demo. The fixed code is shown there. Restart to clear exercises.

## What changed

| Phase | Evidence and limits |
|---|---|
| 0 | Existing print files, claims and demo retained. Local-only launcher refuses production, skips legacy imports and uses temporary storage. The demo renders a local graph and station coordinates. Row-specific checks cover NSE, coverage, daily Warning counts, episode hits, print PDF dimensions (`595.9x841.9 pt` A4 / `2385.1x3371.0 pt` A0) and print word count (< 300). Prose numbers outside tables require careful editorial maintenance alongside `ml.generate_reports --check`. |
| 1 | Retained the importer, station curve registry and track record. Added outcome date checks and scoring to the refresh command. Outcome files must arrive separately. The hosted database needs its own scheduler. Persistence uses the issue-date outcome when available. Existing scores can change with revised observations or thresholds. |
| 2 | Finished integrating the inherited registry, CAP archive, policy engine, decision log and simulation gates. Invalid rows preserve starter villages. The operator attests to reviewing five texts, with server-side equality checks. SQLite triggers resist normal updates and deletes. There is no independent immutable archive, live CAP cancellation handling or licensed flood overlay. |
| 3 | Encrypted consent registry, JOIN and STOP imports, native review with edit history, transport fixtures, and printable pictorial noticeboard card (`web/index.html`). SMS, WhatsApp and IVR contracts run in isolation. No real inbound webhooks, approved voice clips or signed delivery integration. Read-aloud depends on device voices. |
| 4 | Dual superadmin threshold requests, stale-source labels, private API cache exclusion, phone protection, automatic plaintext phone migration (`Database.migrate_plaintext_phones()` & `encrypt-phones` CLI), wired `shadow_outbox` dispatch + `app/sender.py` worker, `CopernicusClient` (`COPERNICUS_EWDS_ENABLED=false`) + `docs/DATA_SOURCES.md`, `GZipMiddleware` & lazy Leaflet loading (71 KB transfer on throttled 360px 3G), backup restore test and container scan configuration. No PostgreSQL cutover, external paging, automatic deletion or full production resilience test. |
| 5 | Operator approval drill, exercise events, staff feedback form, results panel, field guides and interview materials. Data comes from local exercises only. Cohorts are staff assigned. No field evidence collected. |
| 6 | Retained MIT licence. Added contribution, security, conduct, release, partnership and architecture notes. |

## Verification

- 69 tests passed on Windows with Python 3.11 and scikit-learn 1.7.2 (`pytest -v`). One Starlette client deprecation warning. Both 390 px and throttled 360 px Chromium journeys checked axe for serious and critical issues, replay, sign-in, simulation, draft previews, pictorial noticeboard sync, feedback panel and offline fallback. Simulated 360 px 3G load (`1.6 Mbps`, `150 ms` RTT) transferred 71 KB with 677 ms DOMContentLoaded, 786 ms load and 1916 ms FCP without eager Leaflet loading. The demo used loopback in a network-restricted sandbox. No external browser requests were observed.
- The legacy Twilio route test now expects a blocked request and checks the HTTP contract directly with a mocked transport. A stale-cache test expects unavailable. OTP tests explicitly enable demo mode.
- Earlier Lighthouse 12.8.2 baseline against the existing pre-v3 public deployment (`https://jalsanket.vercel.app/`) on 14 December measured performance 40, accessibility 100, best practices 100 and SEO 100. Local v3 bundles lazy-load Leaflet and Chart.js and enable GZip + static Cache-Control headers; public Lighthouse must be re-measured after deployment.
- python -m scripts.shadow_load stored 1,000,000 synthetic keys in one SQLite transaction in 2.64 s. python -m scripts.dashboard_load completed 10,000 local HTML requests in 48.57 s at up to 128 in flight. The 95th percentile from simultaneous task release was 46.62 s including wait time. Neither result demonstrates 10,000 simultaneous readers, rendering, API fan-out or provider throughput.

- Flake8, mypy and generated report checks were run locally. The five requested terms were searched across source and documentation. This is a partial editorial review. External security exercises, a full rights audit, dependency and container scan results and independent accessibility certification are outstanding.

## Model evidence

No new training or tuning was performed. See [the generated results](CLAIMS.md) for all 12 comparisons. The model's daily NSE exceeds persistence in those rows against GloFAS reanalysis. Darakeswar median predictions missed all four Warning episodes. The upper p90 trigger caught three, with 0.18 false alarms per season. The saved comparison does not establish that the regional experiment improves on p90. Gauge validation and independent prospective evidence remain open.

## Required human decisions and inputs

| Owner | Needed before use |
|---|---|
| Water departments | Authorized gauge and discharge series with units, quality flags, station mappings, official danger levels and dated, sourced rating curves |
| District and panchayats | LGD export, coordinate provenance, station assignments, two designated approvers and escalation contacts |
| Data stewards | CAP endpoint permission, cancellation handling, licensed flood extents, Copernicus access and production data terms |
| Communications lead | DLT entity, sender and template approvals, WhatsApp Business registration, provider credentials and authenticated receipt tests |
| Language leads | Independent review of every translation, audio recording and comprehension drill, especially Bhojpuri and Maithili |
| Privacy and security leads | Legal applicability, notices, retention, key custody, migration, deletion and incident process |
| Research and district leads | Letters of support, protocol sign-off, voluntary consent, comparison village selection and shadow pilot permission |
| Maintainers | Review the sequential phase patches, authorize GitHub publication, test deployment and recovery, and approve any later release separately |

See [channels](CHANNELS.md), [operations](OPERATIONS_V3.md), [study protocol](PILOT_METRICS.md), [decisions](DECISIONS.md) and [partnership request](PARTNERSHIP.md).
