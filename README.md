# Journal Review Automation System

Design: `architecture.md`, `Docs/` (v4 diagrams). Plan: `PLAN.md`.

## Run

```sh
# API (terminal 1)
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8787

# Web (terminal 2)
cd frontend
npm install && npm run dev      # http://localhost:5173
```

Tests: `cd backend && .venv/bin/pip install httpx && .venv/bin/python -m unittest test_api`

## Demo script

Log in as admin and open **Editor queue**. Four seeded papers wait at the scope, similarity,
label and shortlist gates. Restarting the API resets them.

New uploads can be steered by words in the abstract: `conceptual` (scope flag),
`replication` (similarity flag), `interdisciplinary` (label review). Otherwise the paper
goes straight to shortlist approval.

## Phase 1 limits

Mock agents and scores, in-memory storage, no API authentication, PDFs are not stored or
parsed, no reviewer portal (responses are simulated from the editor view).
