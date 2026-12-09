# Implementation Plan: Phase 1 (agentic v4)

Source of truth: `Docs/*_v4` (in `~/JourneReview/Docs`) + `architecture.md`.
Design reference: `~/JourneReview/frontend` (v0 build; identical to `Arview/frontend` today).

## What v4 changes vs. the current build
- Stages 2–4 become **agents** (Plagiarism, Classification, Reviewer): each picks tools, produces an adjusted score, and **escalates to the editor** when confidence is low or tools disagree.
- Audit log records **agent actions**, not just AI outputs and overrides.
- Reviewer Agent runs an **invite → replace on decline/timeout → remind/monitor** loop and escalates overdue/conflicting reviews.
- Editor console shows agent recommendations with approve / override / re-run per stage or agent action.

## Scope of this phase (as built)
1. v4 docs copied into `Docs/`; v4 note at the top of `architecture.md`.
2. FastAPI gateway (`backend/app/main.py`) with the state machine and mock agents in `backend/app/pipeline.py`, in memory.
3. Sign-in with signed tokens and role checks (`backend/app/auth.py`); real per-user accounts since the accounts release (see README).
4. Editor queue and submission page in the admin area; the frontend calls the API through `frontend/src/lib/api.ts`.
5. Author status view without reviewer data.

Not in this phase: reviewer portal, PostgreSQL/Celery, real models, user management.

## Verification
- `python -m unittest test_api` and `npm run build` pass.
- Browser run from author upload to final decision.

## Decisions
- The editor uses the existing admin role.
- The FastAPI backend started in this phase.

## Reviewer portal (basic)

1. Link reviewer accounts to the reviewer pool (`reviewerId`): reviewer@demo.org → r1, new reviewer2@demo.org (Amara Nwosu) → r3.
2. `GET /api/reviewer/assignments` lists only the caller's assigned papers (no author identity); `POST /api/reviewer/assignments/{sid}` accepts / declines / completes, sharing logic with the editor's simulated response.
3. Replace the reviewer "Coming soon" page with an Assignments page (title, abstract, status, actions).

## Database and PDF storage (Release 1)

Goal: a restart loses nothing, every PDF version is kept, and moving to AWS (RDS, S3) is a settings
change. API response shapes do not change. One journal only.

Tables: `users`, `reviewers`, `submissions`, `manuscript_files` (one row per version, never
overwritten), `stage_runs`, `assignments`, `audit_events` (the database blocks update and delete).

- PostgreSQL 16 in Docker locally; synchronous SQLAlchemy; Alembic from the first table.
- PDFs go through a storage interface: a local folder now, S3 later.
- A paper's row is locked while it changes, so concurrent actions cannot overwrite each other.
- Settings come from `DATABASE_URL`, `STORAGE_DIR` and `APP_ENV`.
- Demo data is loaded by `python -m app.seed`, refused when `APP_ENV=production`.

Not in this part: real accounts and password hashing (done later), reviewer PDF download, resubmission screen,
task queue, AWS setup.

## Review reports (Release 1)

Goal: a paper can be reviewed and decided end to end, and each role sees only what it should.

- Table `review_reports` (migration 0002): one per assignment, written once when the reviewer
  completes. Recommendation (accept / minor / major revision / reject), comments to the author,
  confidential comments to the editor.
- `POST /api/reviewer/assignments/{sid}/report` completes a review; a reviewer can no longer
  complete without one. The editor's simulate button still completes without a report.
- `GET /api/reviewer/assignments/{sid}/manuscript`: the version the reviewer was sent, only after
  accepting, named `manuscript-{sid}-v{n}.pdf`. Reviewers no longer receive the original file name.
  `GET /api/submissions/{sid}/manuscript` serves the latest version to the editor and the author.
- Editor sees every report. Authors see the decision and, once decided, comments to the author
  only, unnamed.
- Reviewer workload counts accepted, unfinished reviews: +1 on accept, −1 on completion.

Not in this part: due dates and reminders, report attachments, editing a submitted report.

## Classifier groundwork

Goal: everything for a real subdomain classifier that does not need expert labels, so a model can be trained and
switched on the day faculty labels arrive. No model is trained or promoted by this work.

- `correction_labels` (migration 0003): when an editor accepts a paper's labels, the labels and the model's
  suggestion are saved, corrected or not. `python -m training.export` turns them into training data; `--summary`
  gives the override rate per model version, the signal that retraining is due.
- Subdomain list as data (`app/taxonomy.json`), starting with five names, to be confirmed by faculty.
- `backend/training/` (human-run, never automatic): `check_labels` (validate a spreadsheet, expert agreement),
  `train` (LogReg, MLP and gradient boosting on SPECTER2 embeddings, multi-label, Platt-calibrated, consensus
  threshold chosen on a calibration split, results on a held-out test split, optional learning curve), `promote`
  (writes `CURRENT`; models are promoted manually). `template.csv` and `LABELLING.md` are for faculty.
- `app/classifier.py` serves the promoted model. With none promoted the old keyword stand-in runs unchanged.
- Suggest-only stays on: the editor reviews every paper's labels (architecture.md §7.4) unless
  `CLASSIFIER_AUTO_ACCEPT=1`, which should be turned on only once editors rarely change the labels.

Differences from the first plan, and why:
- The third model is scikit-learn's gradient boosting, not XGBoost: XGBoost needs the `libomp` system library,
  which is not installed here, and I did not change the machine for it. It can be swapped in later.
- A `promote` step was added, so a freshly trained model never goes live by itself.
- Export lives in `backend/training/` with the other human-run scripts, not under `app/`.

Not in this part: the trained model (needs labelled papers), scope-threshold calibration from editor overrides,
per-subdomain fairness checks, MLflow or another model registry (versions are plain folders for now).
