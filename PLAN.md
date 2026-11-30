# Implementation Plan: Phase 1 (agentic v4)

Source of truth: `Docs/*_v4` (in `~/JourneReview/Docs`) + `architecture.md`.
Design reference: `~/JourneReview/frontend` (v0 build; identical to `Arview/frontend` today).

## What v4 changes vs. the current build
- Stages 2–4 become **agents** (Plagiarism, Classification, Reviewer): each picks tools, produces an adjusted score, and **escalates to the editor** when confidence is low or tools disagree.
- Audit log records **agent actions**, not just AI outputs and overrides.
- Reviewer Agent runs an **invite → replace on decline/timeout → remind/monitor** loop and escalates overdue/conflicting reviews.
- Editor console shows agent recommendations with approve / override / re-run per stage or agent action.

## Scope of this phase (frontend-first, mock API)
Keep the mock `lib/api.ts` pattern, so FastAPI can replace it later without UI changes.

1. **Copy v4 docs** into `Arview/Docs/`; update `architecture.md` header/sections for agents (short diff only).
2. **Data model (seed.ts)**
   - Full state machine from §8 (`*_FLAGGED`, `CLASSIFICATION_REVIEW`, `SHORTLIST_PENDING`, `INVITING`, `AWAITING_DECISION`, …).
   - New types: `PipelineRun` (stage, status, score, evidence, toolsUsed, modelVersion), `AgentAction`, `StageDecision`, `ReviewAssignment`, `AuditEntry`.
   - Seed runs/assignments/audit for existing submissions so every queue has data.
3. **Mock orchestrator (`lib/pipeline.ts`)**
   - On submit: simulate Ingestion → Scope → Plagiarism Agent → Classification Agent → Reviewer Agent rank, with deterministic mock scores, stopping at each human checkpoint.
   - `decide(submissionId, stage, approve|override|rerun, reason)` advances state and writes audit entries.
4. **Editor oversight console** (admin role, new `/admin/queue` + `/admin/articles/:id`)
   - Queue tabs: Scope flags · Similarity reports · Label corrections · Shortlists · Escalations.
   - Submission detail: stage timeline, per-stage evidence card (score, tools called, agent rationale), approve/override/re-run with required reason, audit trail.
5. **Author**: status timeline on My Submissions (author-safe states only; no reviewer identities).
6. **Out of this phase**: reviewer portal (stays ComingSoon), FastAPI/Postgres/Celery backend, real SPECTER2/classifier wiring (`Journal_Classifier` backend reused in phase 2).

## Verification
- `npm run build` passes (tsc).
- Manual run: author submits → item appears in editor queue → override/confirm paths all reach the expected state and appear in audit log.

## Open questions for review
- Editor = existing `admin` role, or add a separate `editor` role/login? (Plan assumes reuse admin.)
- Start the FastAPI backend in this phase instead of mock?
