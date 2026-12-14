# 2027 shadow pilot · proposed preregistration

Freeze this version, the comparison village assignments and observation dates before recruitment.
Record the commit and district approval in the study log. No field results are available.

Only approved mock dispatches enter the shadow denominator. Dry runs and ad hoc previews are excluded.
Record observed exercise events through POST /api/pilot/events with message_id, kind and occurred
(an ISO timestamp with offset). Use delivered, read, answered, reply, false_alarm or outcome.
A reply records occurrence only. Keep the first entry for each kind. Do not infer delivery from queuing.
No data about real carrier performance can be inferred.

| Measure | Fixed calculation |
|---|---|
| Delivery | First confirmed deliveries within 600 seconds divided by all included sends. Missing receipts count against delivery. |
| Lead time | Mean minutes between send and matched outcome. Show matched count, exclude missing outcomes. |
| Comprehension | Fraction answering yes to understanding. Record self-report separately from teach-back notes. |
| Action | Fraction choosing any action except none. |
| Tolerance | Fraction willing to accept another alert following a false alarm. |
| Comparison | Report each feedback proportion separately for shadow and comparison respondents. No causal inference. |

Use the operator feedback form once per consenting interview. Assign groups by the frozen village list
and keep that list outside the form. Never withhold official communication from either group.
GET /api/pilot/metrics computes results from the exercise database. Use a separate database per study.
An empty denominator is missing evidence. Repeated submissions cannot be linked or deduplicated.

## Panchayat staff guide

1. Confirm the exercise is authorised. Check station, assigned village, date, source freshness
   and district bulletin. If unavailable or inconsistent, stop and ask the designated district officer.
2. Explain that Watch and Warning are model-relative. A village assignment does not identify affected homes.
3. Preview every language. Compare names, timing and instructions with the district-approved script.
   Record sources, reason and reviewer identities. Require a second independent operator for the exercise.
4. Simulate only. Record timestamps from evidence. On a suspected false alarm pause, log the discrepancy,
   inform the designated officer and follow their correction procedure. Never improvise an all-clear.

## Volunteer guide

1. Explain the exercise in the participant’s preferred language. Ask whether it is a convenient time.
2. Read the consent statement below. A missed call is a request for contact. Obtain explicit agreement.
3. Confirm the imported village, language and permitted channel. Demonstrate STOP. Keep personal
   contact details outside the interview notes. Do not enter real contacts during an unapproved drill.
4. Ask the participant to explain the message in their own words. Record only agreed answers.
   Stop immediately on request. Refer questions about actual river conditions to district staff.

## Interview kit for 30 conversations

Aim for five conversations in each group — villagers, panchayat staff, block development officers,
disaster officers, ASHA workers and teachers. This is a recruitment target, not completed research.

**Consent script** — We are testing a practice message. It is not an official warning.
Participation is voluntary and has no effect on services. You can skip questions or stop.
We would like to count anonymous answers about understanding and actions. We will not record
your name, phone or audio. Once combined, your anonymous answers cannot be retrieved individually.
May we continue and count your answers? Record agreement before proceeding. Seek separate permission for registration.

Ask where the last warning came from, which words are unclear, what they would do first,
who could help check the message, what happens without signal and whether a false alarm changes trust.
Use the same wording in both groups. Avoid prompting the desired action.

For consenting participants use one CSV row per conversation with the header
role,group,language,understood,action,barrier. Use yes/no for understood and one barrier code
from language, timing, connectivity, trust, other or none. Run python -m scripts.summarize_notes FILE.csv.
