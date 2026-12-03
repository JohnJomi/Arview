# Journal Review Automation System

Design: `architecture.md`, `Docs/` (v4 diagrams). Plan: `PLAN.md`.

## Run

```sh
# API (terminal 1)
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -c constraints.txt
export DEMO_PASSWORD=...   # choose one; it is the sign-in password for the demo accounts
.venv/bin/uvicorn app.main:app --port 8787

# Web (terminal 2)
cd frontend
npm install && npm run dev      # http://localhost:5173
```

Tests: `cd backend && .venv/bin/pip install httpx && .venv/bin/python -m unittest test_api`

End-to-end (Playwright, starts both servers itself; stop any API already on port 8787 first):
`cd frontend && npx playwright install chromium && npm run e2e`

## Demo script

Log in as admin and open **Editor queue**. Four seeded papers wait at the scope, similarity,
label and shortlist gates. Restarting the API resets them.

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

Mock agents and scores after scope, in-memory storage, PDFs are not stored. The reviewer portal is
basic: reviewers with an account (`reviewer@demo.org` = Sarah Whitfield, `reviewer2@demo.org` =
Amara Nwosu) see papers once the editor approves them on a shortlist, and can accept, decline or mark
complete. There are no manuscript downloads or report forms yet. Responses for reviewers without an
account are still simulated from the editor view.

**Do not expose the API beyond localhost.** Sign-in uses demo accounts that share
the `DEMO_PASSWORD` you set (if unset, the API logs a random one), with no rate limiting or TLS. Authors
only receive their own submissions, without reviewer data; editor actions need the admin role.
Restarting the API signs everyone out.
