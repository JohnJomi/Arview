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
3. Demo sign-in with signed tokens and role checks (`backend/app/auth.py`).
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
