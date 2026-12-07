# Journal Review Automation System

Design: `architecture.md`, `Docs/` (v4 diagrams). Plan: `PLAN.md`.

## Run

Needs Docker (for PostgreSQL), Python and Node.

```sh
# Database (from the repository root; listens on localhost:5433)
docker compose up -d --wait

# API (terminal 1)
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -c constraints.txt
.venv/bin/alembic upgrade head     # create or update the tables
.venv/bin/python -m app.seed       # demo accounts and papers, only into an empty database
export DEMO_PASSWORD=...   # choose one; it is the sign-in password for the demo accounts
.venv/bin/uvicorn app.main:app --port 8787

# Web (terminal 2)
cd frontend
npm install && npm run dev      # http://localhost:5173
```

Tests (database running): `cd backend && .venv/bin/pip install httpx && .venv/bin/python -m unittest test_api test_storage test_persistence`.
They wipe and use their own `arview_test` database.

End-to-end (Playwright, starts both servers itself on an `arview_e2e` database; stop any API already on port 8787 first):
`cd frontend && npx playwright install chromium && npm run e2e`

## Data and settings

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | local Docker database | Required when `APP_ENV=production` |
| `STORAGE_DIR` | `backend/storage/` | Where uploaded PDFs are kept |
| `APP_ENV` | `development` | `production` refuses demo data |

Every uploaded PDF is kept as a numbered version. Back up the database and `STORAGE_DIR` together.
If the database connection fails during an upload's commit, the PDF is kept, because the row may have been saved.
`cd backend && .venv/bin/python -m app.cleanup` removes PDFs over an hour old that no row points at (`--dry-run` lists them only).
Reviewers download the PDF after accepting; the file is named `manuscript-<id>-v<n>.pdf`, never the
author's own file name. Seed papers have no PDF.
To start the local database again from nothing: `docker compose down -v` (this deletes its data),
then repeat the database, migration and seed steps.

Change tables by editing `app/models.py`, then
`.venv/bin/alembic revision --autogenerate -m "..."`; review the generated file before applying it.

The audit table rejects updates and deletes through a trigger. A table owner can remove a trigger, so
in production the application should connect as a user that does not own the tables.

## Demo script

Log in as admin and open **Editor queue**. Four seeded papers wait at the scope, similarity,
label and shortlist gates. Changes are kept across restarts.

**Scope** has two parts. Topical fit is SPECTER2 similarity (run locally) to the AMJ scope
profile in `backend/app/scope_profile/amj.json`. The default threshold is 0.88, and you can
change it with `SCOPE_THRESHOLD`. Type fit is checked with text rules: methods and results
sections, empirical data, theory, and not conceptual or education-focused. If the model
can't load, topical fit falls back to keyword rules. The first run downloads about 440 MB
of model weights. Upload the files in `backend/samples/` (title and abstract are in the
matching `.txt`): `01` passes, `02` and `03` are flagged. To recalibrate the threshold, run
`python samples/calibrate_scope.py`.

The later stages are still mocks, steered by words in the abstract: `replication` (similarity flag), `interdisciplinary` (label review). Otherwise the paper
goes straight to shortlist approval.

## Phase 1 limits

Mock agents and scores after scope. PDFs are stored but cannot be downloaded in the app yet. The reviewer portal is
basic: reviewers with an account (`reviewer@demo.org` = Sarah Whitfield, `reviewer2@demo.org` =
Amara Nwosu) see papers once the editor approves them on a shortlist, and can accept, decline or mark
complete. There are no manuscript downloads or report forms yet. Responses for reviewers without an
account are still simulated from the editor view.

**Do not expose the API beyond localhost.** Sign-in uses demo accounts that share
the `DEMO_PASSWORD` you set (if unset, the API logs a random one), with no rate limiting or TLS. Authors
only receive their own submissions, without reviewer data; editor actions need the admin role.
Restarting the API signs everyone out.
