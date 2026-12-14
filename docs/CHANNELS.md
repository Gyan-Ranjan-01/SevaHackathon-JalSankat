# Shadow registration and review

Use only disposable contacts in the demo. Keep the operator directory separate.
For a local registration exercise generate a Fernet key with cryptography.fernet.Fernet.generate_key().
Store it in a secret manager as JALSANKET_PHONE_KEY, outside Git and database backups.
The same key is required for STOP lookup. Do not rotate it without migrating existing records.

A superadmin submits csv_text to POST /api/registrations/panchayat using the header
phone,command,language,lgd_code,station_id,consent. Obtain explicit JOIN with consent in the
chosen language before entry. Record the exact words and imported LGD assignment.
The server timestamps registration in UTC. A STOP row only requires phone and command.
STOP deletes the resident record. The whatsapp and missed_call route suffixes simulate
staff-confirmed events. A missed call alone conveys no consent.

## Translation review

Export GET /api/templates as JSON. A designated independent native speaker checks the exact
text, placeholders, pronunciation and action with district staff. Return level, language and text
to POST /api/templates/reviews using that reviewer's superadmin session. Check version history
at GET /api/templates/{level}/{language}/history. Editing resets the status. Bhojpuri and
Maithili audio remain draft. Browser speech depends on local voices and is not validated audio.

## Before any live integration

- Obtain district sign-off, sender identity and provider sandbox access.
- Confirm applicable DLT registration, approved headers, consent wording, template IDs and
  substitution rules with the operator. Match every language and severity to its exact template.
- Verify the WhatsApp Business account and originating number, obtain template approval,
  document opt-in and opt-out handling and configure authenticated delivery callbacks.
- Test rejection, timeout, duplicate notification, status reconciliation and key rotation.
  Exercise fallback only after definite failure and only across consented channels.
- Require separate sign-off for release. The web app currently blocks external dispatch.
  SandboxChannel is a transport contract. Its inputs are test fixtures, never authorization.
