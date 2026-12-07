# Project status: Journal Review Automation System

As of 3 December 2026, branch `feat/database-storage` (not yet merged). Measured against `architecture.md`.

**In short:** the demo flow works end to end. **Release 1 is about 55% complete, with a target of 30 working days.**

Release 1 covers the web app, workflow, accounts, database and file storage, the reviewer portal, email invitations and basic deployment with TLS. It does **not** include real plagiarism or classification models; those are in later releases.

## Checks

Run on 3 December on this branch, except the recording (2 December).

| Check | Result |
|---|---|
| Backend tests (`python -m unittest test_api test_storage test_persistence`) | 26 passed |
| Frontend production build (`npm run build`) | Passed |
| Playwright test (`npm run e2e`) | 1 passed (reviewer flow only) |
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

## What is simulated or limited

- **Plagiarism and classification are mocks.** Their scores are not real analysis.
- **Reviewer matching is partly mock.** Conflict (same institution) and workload filters are rules; the base fit score is a stand-in.
- **Reviewer workload is fixed** and does not change when someone is assigned.
- **Invitations are simulated.** No email is sent.
- **"Mark review complete" has no report**, recommendation or comments.
- **Reviewers cannot read the paper.** They see title, abstract and keywords; PDFs are stored, but there is no download yet.
- **Double-blind is partial:** author fields are hidden, but nothing removes names written in the title or abstract.
- **Authors see "Decided"** in their list, not accept / revise / reject.
- **No resubmission screen,** so every paper has only version 1.
- **No backups or cloud storage yet;** the database and PDFs are on one machine.
- **Admin Users and Reviewers pages use mock data.**
- **Not safe to expose beyond localhost:** shared demo password, no TLS or rate limiting.

## Release 1 progress

The weights and completion figures are judgement calls, not measurements. Deployment is not started and is not weighted here.

| Area | Weight | Complete | Contribution |
|---|---:|---:|---:|
| Frontend views | 15 | 70% | 10.5 |
| API, workflow, audit | 15 | 55% | 8.3 |
| Authentication and security | 8 | 25% | 2.0 |
| Database and file storage | 12 | 80% | 9.6 |
| Notifications and reminders | 4 | 0% | 0 |
| **Total** | **54** | | **30.4, about 56%** |

## Release 1: left to do

Working days for one developer using an AI coding assistant. These are rough.

| # | Task | Days |
|---|---|---:|
| 1 | Real accounts, password hashing, admin user and reviewer management, rate limiting | 4–6 |
| 2 | Finish reviewer portal: download, report form, recommendation, due dates | 3–5 |
| 3 | Editor review-status page, decision shown to authors | 2–3 |
| 4 | Email invitations, reminders, timeouts | 3–4 |
| 5 | Basic deployment with TLS, S3 storage and backups | 3–4 |
| | **Total** | **15–22** |

The target of 30 working days leaves little spare.

## Later releases (not in the 30 days)

- Task queue and GROBID ingestion.
- Scope matcher calibration and evidence.
- Plagiarism checking, including Turnitin.
- Classifier integration and retraining.
- Reviewer matching by expertise.
- Model registry, monitoring and wider testing.

## Blockers outside the code

These can add calendar time that the estimates do not include.

- Turnitin / iThenticate licence and consent wording.
- Labelled management papers for retraining the classifier and calibrating thresholds.
- Faculty confirmation of the subdomain taxonomy and scope profile.
- Blind-review policy.
- Access to, and the format of, the real reviewer database.
