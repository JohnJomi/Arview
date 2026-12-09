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
export DEMO_PASSWORD=...   # choose one; the demo users all get it as their password (development only)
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
| `CLASSIFIER_DIR` | `backend/models/classifier/` | Trained classifier versions, and the `CURRENT` file naming the live one |
| `CLASSIFIER_AUTO_ACCEPT` | off | Set to `1` to let a confident, agreeing classifier skip the editor's label review. Leave it off until the override rate is low |
| `TURNITIN_ENABLED` | off | Set to `1` to run the plagiarism stage through Turnitin instead of the mock. The manuscript PDF leaves our servers, so only after the licence and consent wording are settled |
| `TURNITIN_URL`, `TURNITIN_API_KEY`, `TURNITIN_EULA_VERSION` | unset | All three are needed once enabled (`https://<tenant>.turnitin.com/api/v1`, from the licence). Never commit the key |
| `TURNITIN_THRESHOLD` | `0.25` | A similarity at or above this goes to the editor. Also `TURNITIN_TIMEOUT_S` (120), `TURNITIN_POLL_S` (3), `TURNITIN_INTEGRATION_NAME` (`Arview`), `TURNITIN_INTEGRATION_VERSION` (`1.0`) |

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

## Turnitin (plagiarism stage)

`backend/app/turnitin.py` is a client for the Turnitin Core API, wired into the plagiarism stage but **off and
never run against the real service**: the API reference comes with the licence, so the routes and field names
(marked `# TCA:`) must be checked against it, then run once against Turnitin's sandbox, before going live.
A score at or above the threshold, a failed check, a missing PDF or a missing setting all go to the editor;
a paper is never passed unchecked. Only an opaque reference is sent as owner, never an author's name, and the
app never asks Turnitin to add the manuscript to its repository. Tests use a fake server (`test_turnitin.py`).

## Classifier (subdomain labels)

Until a model is trained and promoted, the classification stage is a keyword stand-in. A real model needs papers
that experts have labelled by subdomain; `backend/training/LABELLING.md` and `template.csv` are what to send them.
The subdomain list is `backend/app/taxonomy.json`. Every step is run by a person, from `backend/`:

```sh
.venv/bin/python -m training.check_labels labelled.csv            # problems, counts per subdomain, expert agreement
.venv/bin/python -m training.train labelled.csv --learning-curve  # trains a new version; reads metrics.json
.venv/bin/python -m training.promote <version>                    # makes it live (restart the API); --clear turns it off
```

- Every time an editor accepts or corrects a paper's labels, the labels and the model's suggestion are saved
  (`correction_labels`). `python -m training.export` writes them as training data and `--summary` shows how often
  editors left the model's labels unchanged, which is the signal to retrain. The export holds manuscript text:
  it is owner-only and git-ignored, like `backend/models/`.
- A live model only suggests: the editor still reviews every paper unless `CLASSIFIER_AUTO_ACCEPT=1`.
- Models are Python pickle files, so load only ones you trained yourself.
- `python -m training.make_practice_data` fetches a rough practice set from OpenAlex (automatic labels, about
  5 minutes). Use it to check the pipeline runs, not to judge quality.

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

Mock agents and scores after scope (classification uses a trained model only once one is promoted). Reviewers
with an account (`reviewer@demo.org` = Sarah Whitfield, `reviewer2@demo.org` = Amara Nwosu) see papers once the
editor approves them on a shortlist, and can accept, decline, download the PDF and submit a report. Responses for
reviewers without an account are still simulated from the editor view, without a report.

### Accounts

- **Authors register themselves** (`/register`) with a password of at least 10 characters. **Reviewers and admins
  are invited by an admin** (Admin > Users > Invite user). No e-mail is sent yet: the admin is shown a one-time
  link (valid 72 hours, shown once) to hand over. The same page issues a reset link, and deactivates or
  reactivates an account. A deactivated person is signed out at once and is not offered papers.
- Passwords are stored as scrypt hashes. Changing or resetting one ends the sessions that were open.
- Five wrong passwords lock that account for 15 minutes; one address that fails ten times in five minutes is
  refused. The address limit is held in the API's memory and keys on the connecting address, so behind a proxy
  run uvicorn with `--proxy-headers --forwarded-allow-ips=<the proxy>` (otherwise every user shares one address),
  and repeat the limit at the proxy.
- The demo users (`python -m app.seed`) all get `DEMO_PASSWORD`; demo data is refused in production. A database
  created before accounts existed has no password hashes: reload the demo with `python -m app.seed --reset`, or
  issue each real user a link.
- Set `AUTH_SECRET` (32+ characters) in production; without it the API refuses to start there. Without it in
  development a random key is used and a restart signs everyone out.

**Do not expose the API beyond localhost yet:** there is no TLS and no e-mail yet.
Authors only receive their own submissions, without reviewer data; editor actions need the admin role.
