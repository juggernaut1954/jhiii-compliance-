# ARA V1.0 controlled-pilot release candidate
Date: 2026-11-29

## Scope
Supervised demonstrations with fictional institutional data only. Not a regulatory compliance certification, comprehensive legal inventory, or production banking authorization.

## Baseline
- Frontend code: 6b8c776cf8c431b80f7d9e5bab1fa67d0f5bd5e6 (scope and batch description copy changes after tested frontend 1f2e4fab2f09ccced6a046e0ddbcd7a090644456).
- Worker: af190e3f0fdcb548ea9528eaf8899815b1c2dd75.
- Database migration: 20261129124112, ara_pilot_final_table_security.
- Existing frontend: https://jhiii-ara-institutional-pilot.onrender.com
- Existing worker in automatic mode; default three segments per invocation subject to shared daily allowance. No plan upgrade.

## Acceptance evidence
- 12 prior authenticated institutional workflow checks.
- Three rollback-only simultaneous transaction probes with distinct backend sessions and observed blocking.
- Assignment correction audit 7, assignment 6; original owner and deadline preserved.
- Minnesota lifecycle audit 8, documents 1 and 13; Southwest Border audit 3 withdrawn by audit 6. Original audit records preserved.
- Browser extraction queue: 25 documents, 1 published, 5/264 segments completed, zero intervention required at check time.
- Browser compliance summary: 3 assignments, 1 completed, 2 outstanding, 33.33% completion, 1 evidence recheck, 0 eligibility recheck, 1 due within seven days, 0 overdue; certification false.
- Browser sign-out and account switch: Institution 4 sees zero obligations; Institution 3 retains three.
- Final database regression: six assertions passed with intentional rollback; all 37 regular tables in public and ara_private have RLS enabled; no anon/authenticated direct SELECT/INSERT/UPDATE/DELETE/TRUNCATE privilege on these tables at verification.
- Prior regression and browser checks are historical observations, not a full independent security assessment.

## Release restrictions
Use synthetic documents and supervised accounts; no actual customer records, sensitive bank data, automated legal decisions or claims of full coverage. Prior evidence acceptance does not certify a bank. Extraction heuristics miss obligations; human source review mandatory. Latest inventory has 259 unprocessed segments. Deadline extensions not supported. Lifecycle withdrawals blocked where earlier assessments exist; independent reconciliation required. Password leak protection unavailable on current free plan; MFA, immediate access-token invalidation, independent penetration/load tests, disaster recovery/restore testing, privacy review, operational SLA, and legal coverage validation remain production gates. No full backup/restore or production load test performed. Public-facing application URL is not a public commercial launch. Direct table access is intentionally denied, so no-policy RLS advisories need not be resolved by granting broad policies.

## Operator procedure
Use designated test compliance officer, contributor and independent reviewer accounts. Demonstrate source review, applicability, assignment, file verification, independent evidence review, completion, reporting, corrections, and tenant isolation. Do not share credentials. If a failure arises, stop demo, record timestamp and audit IDs, inspect Render logs and database state; do not erase audit history. Freeze new feature development until release smoke test. Record deployed commit and migration before each demo. Rollback requires compatibility assessment, not deletion of audit history.

## Release decision
Functional acceptance supports a controlled demonstration release candidate; deploy the copy-only frontend update and confirm availability. Production banking release is not approved.
