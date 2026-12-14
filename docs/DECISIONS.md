# v3 architecture decisions

## 01 · Model evidence

Retain walk-forward evaluation against modelled discharge. Preserve the issue date and score only after the outcome date. A station rating curve needs a source. Registry values do not automatically turn the risk engine into an official gauge warning. Historical scores and prospective monitoring answer different questions.

## 02 · Local geography and provenance

Use LGD codes and record who assigned each checkpoint. A person assigning a station cannot establish a flood footprint. Keep imported CAP records in an operator archive until feed authenticity, cancellation handling and terms are resolved.

## 03 · Human control

The composer presents every language. Re-render on the server and compare the submitted text before saving. Serialize decisions and cap checks in SQLite. Keep simulations separate from public communication. Receipt ambiguity stops fallback. No channel may infer consent from an unanswered call.

## 04 · Data separation

Use different storage for staff test numbers, resident consent, identity-free feedback and decisions. Keep keys outside the database. Serve offline public data from an allowlist. Use a disposable demo database so exercise entries never become resident records.

## 05 · Storage and operations

SQLite supports local exercises and repeatable tests. It does not establish that production concurrency, failover or data retention requirements are met. Keep the shadow queue disconnected from live providers. Moving to PostgreSQL requires migration rehearsal, reconciliation after crashes, a shared scheduler and sender, and a measured multi-user test.

## 06 · Evaluation and release

Freeze study metrics before enrollment. Separate missing observations from negative outcomes and comparison responses from shadow participants. Require human review of releases and a separate district decision before any pilot.
