# Project status: Journal Review Automation System

As of 9 December 2026, on `main` (PRs #5 to #8 are merged: database, review reports, classifier groundwork, and the classifier gate with the Turnitin client). Measured against `architecture.md`.

**In short:** the demo flow works end to end. **Release 1 is about 66% complete, with a target of 30 working days.**

Release 1 covers the web app, workflow, accounts, database and file storage, the reviewer portal, email invitations and basic deployment with TLS. It does **not** include real plagiarism checking. The subdomain classifier has been moved up: its groundwork is built, but it cannot be trained until faculty provide labelled papers (see below).

## Checks

Run on 9 December on the PR #8 branch before merging, except the recording (2 December).

| Check | Result |
|---|---|
| Backend tests (`python -m unittest test_api test_storage test_persistence test_classifier test_turnitin`) | 103 passed |
| Frontend production build (`npm run build`) | Passed |
| Playwright tests (`npm run e2e`) | 2 passed: reviewer portal, and upload to decision with a real PDF. The classifier walkthrough is opt-in and passed too (`E2E_CLASSIFIER_DEMO=1 npx playwright test e2e/classifier-demo.spec.ts`). One earlier run of the second test failed once and could not be reproduced in the next three runs; the cause is unknown |
| Migrations `0002` and `0003` upgrade, downgrade, upgrade | Passed |
| Walkthrough recording (`demo/walkthrough.mp4`, 1m 46s) | Recorded; checked from still frames, not watched in full |

## Done

### App, workflow and scope check
- React frontend: role-based sign-in, author upload and status, admin console.
- FastAPI backend: workflow states, editor approve / override / re-run, audit log, role checks.
- Scope check: SPECTER2 similarity to an AMJ profile (threshold 0.88) plus text rules for paper type.
- PDF text extraction and sample manuscripts.

### Reviewer portal and testing (merged in PR #3)
- Reviewer Assignments page: view paper details, accept, decline, mark complete.
- Two reviewer logins: Sarah Whitfield (`reviewer@demo.org`) and Amara Nwosu (`reviewer2@demo.org`).
- Reviewer API that returns only the caller's papers, without author identity.
- One new backend test, one Playwright test, and a walkthrough video script.
- Button spacing fix, and updates to README, PLAN and one editor page note.

### Database and file storage
- PostgreSQL with Alembic migrations: users, reviewers, submissions, file versions, checks, assignments, audit log.
- Uploaded PDFs are kept as numbered versions in a local folder, behind an interface S3 can replace.
- A paper is locked while it changes; the database blocks edits to the audit log.

### Classifier groundwork and gate (merged in PRs #7 and #8)
- The editor's accepted or corrected labels are saved beside the model's suggestion (`correction_labels`), and can be exported as training data.
- Human-run training scripts: spreadsheet checker (counts, expert agreement), trainer (three models, calibrated, held-out test, learning curve), and a promote step. A labelling template and instructions for faculty are in `backend/training/`.
- A promoted model is served by the app and only suggests labels; the editor still reviews every paper. When the model is not confident, no label is filled in and the editor must choose (`needsManual`). The subdomain list is served to the editor, and approval is checked against it.
- The subdomain list is now eight OpenAlex topics from a practice dataset, not the faculty's list. Replace it and retrain before relying on it; reviewer domains must use the same names. With no model, the old keyword stand-in runs.
- **No real model has been trained.** The tests use synthetic data and prove the machinery, not accuracy. A practice run on 255 OpenAlex papers (automatic, noisy labels) trained and served a model end to end with real SPECTER2: macro F1 0.76 on 51 test papers against 0.10 for always guessing the most common area. That shows the pipeline works, not how good a real model would be.

### Review reports (merged in PR #6)
- Reviewers download the PDF after accepting, under a neutral file name, and complete a review by submitting a report: recommendation, comments to the author, confidential comments to the editor.
- The editor sees every report before deciding. Authors see Accepted / Revision requested / Rejected and, once decided, the comments meant for them, unnamed.
- Reviewer workload goes up on accept and down on completion.
- Reviewers no longer receive the uploaded file name, which often holds the author's name.

## What is simulated or limited

- **Plagiarism is a mock unless Turnitin is switched on.** A Turnitin Core API client exists (`app/turnitin.py`, `TURNITIN_ENABLED=1`) but was written without Turnitin's API reference and has never run against the real service. It escalates every failure and every high score to the editor. Do not enable it before the licence, the real-service check, and the authors' consent wording are settled: the PDF leaves our servers.
- **Classification is a keyword mock until a model is trained.** Training needs expert-labelled management papers (30 per subdomain at minimum, 50 to 100 for a first usable model) and faculty sign-off on the subdomain list.
- **Reviewer matching is partly mock.** Conflict (same institution) and workload filters are rules; the base fit score is a stand-in.
- **Invitations are simulated.** No email is sent.
- **Seed papers have no PDF;** only uploaded papers can be downloaded.
- **No review due dates or reminders.** A simulated completion (for reviewers without an account) has no report.
- **Double-blind is partial:** author fields are hidden, but nothing removes names written in the title or abstract.
- **No resubmission screen,** so every paper has only version 1.
- **No backups or cloud storage yet;** the database and PDFs are on one machine.
- **Admin Users and Reviewers pages use mock data.**
- **Not safe to expose beyond localhost:** shared demo password, no TLS or rate limiting.

## Release 1 progress

The weights and completion figures are judgement calls, not measurements. Deployment is not started and is not weighted here.

| Area | Weight | Complete | Contribution |
|---|---:|---:|---:|
| Frontend views | 15 | 85% | 12.8 |
| API, workflow, audit | 15 | 75% | 11.3 |
| Authentication and security | 8 | 25% | 2.0 |
| Database and file storage | 12 | 80% | 9.6 |
| Notifications and reminders | 4 | 0% | 0 |
| **Total** | **54** | | **35.7, about 66%** |

## Release 1: left to do

Working days for one developer using an AI coding assistant. These are rough.

| # | Task | Days |
|---|---|---:|
| 1 | Real accounts, password hashing, admin user and reviewer management, rate limiting | 4–6 |
| 2 | Review due dates and overdue handling | 1–2 |
| 3 | Email invitations, reminders, timeouts | 3–4 |
| 4 | Basic deployment with TLS, S3 storage and backups | 3–4 |
| | **Total** | **11–16** |

Outside this total, once faculty labels arrive: train and promote the first classifier (about 1 day), then
review editors' overrides before considering auto-accept.

The target of 30 working days leaves little spare.

## Later releases (not in the 30 days)

- Task queue and GROBID ingestion.
- Scope matcher calibration and evidence.
- Plagiarism checking, including Turnitin.
- Classifier retraining on editor corrections, and per-subdomain fairness checks.
- Reviewer matching by expertise.
- Model registry, monitoring and wider testing.

## Blockers outside the code

These can add calendar time that the estimates do not include.

- Turnitin / iThenticate licence and consent wording.
- **Labelled management papers for the classifier** (and for calibrating thresholds). To be requested from faculty.
- Faculty confirmation of the subdomain taxonomy and scope profile.
- Blind-review policy.
- Access to, and the format of, the real reviewer database.
