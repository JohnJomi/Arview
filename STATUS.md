# Project status: Journal Review Automation System

As of 3 December 2026, `main` after PR #3. Measured against `architecture.md`.

**In short:** the demo flow works end to end. **Release 1 is about 40% complete, with a target of 30 working days.**

Release 1 covers the web app, workflow, accounts, database and file storage, the reviewer portal, email invitations and basic deployment with TLS. It does **not** include real plagiarism or classification models; those are in later releases.

## Checks

Run on 3 December, before PR #3 was merged, except the recording (2 December).

| Check | Result |
|---|---|
| Backend tests (`python -m unittest test_api`) | 16 passed |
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

## What is simulated or limited

- **Plagiarism and classification are mocks.** Their scores are not real analysis.
- **Reviewer matching is partly mock.** Conflict (same institution) and workload filters are rules; the base fit score is a stand-in.
- **Reviewer workload is fixed** and does not change when someone is assigned.
- **Invitations are simulated.** No email is sent.
- **"Mark review complete" has no report**, recommendation or comments.
- **Reviewers cannot read the paper.** They see title, abstract and keywords; PDFs are not stored.
- **Double-blind is partial:** author fields are hidden, but nothing removes names written in the title or abstract.
- **Authors see "Decided"** in their list, not accept / revise / reject.
- **Data is in memory.** Restarting the API loses it.
- **Admin Users and Reviewers pages use mock data.**
- **Not safe to expose beyond localhost:** shared demo password, no TLS or rate limiting.

## Release 1 progress

The weights and completion figures are judgement calls, not measurements. Deployment is not started and is not weighted here.

| Area | Weight | Complete | Contribution |
|---|---:|---:|---:|
| Frontend views | 15 | 70% | 10.5 |
| API, workflow, audit | 15 | 55% | 8.3 |
| Authentication and security | 8 | 25% | 2.0 |
| Database and file storage | 12 | 0% | 0 |
| Notifications and reminders | 4 | 0% | 0 |
| **Total** | **54** | | **20.8, about 40%** |

## Release 1: left to do

Working days for one developer using an AI coding assistant. These are rough.

| # | Task | Days |
|---|---|---:|
| 1 | PostgreSQL, migrations, PDF storage | 5–7 |
| 2 | Real accounts, password hashing, admin user and reviewer management, rate limiting | 4–6 |
| 3 | Finish reviewer portal: download, report form, recommendation, due dates | 3–5 |
| 4 | Editor review-status page, decision shown to authors | 2–3 |
| 5 | Email invitations, reminders, timeouts | 3–4 |
| 6 | Basic deployment with TLS | 2–3 |
| | **Total** | **19–28** |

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
