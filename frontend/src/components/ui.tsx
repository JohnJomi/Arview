import type { ReactNode } from 'react'
import type { SubmissionState } from '../data/seed'

export function BrandMark() {
  return (
    <svg className="brand-mark" viewBox="0 0 22 22" aria-hidden="true">
      <rect x="1" y="1" width="20" height="20" rx="6" fill="#0D0E0A" />
      <path d="M6.5 11.5l3 3 6-7" stroke="#C8F04B" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

const STATE_META: Record<SubmissionState, { label: string; tone: 'ok' | 'bad' | 'wait' }> = {
  SUBMITTED: { label: 'Submitted', tone: 'wait' },
  SCOPE_FLAGGED: { label: 'Scope flagged', tone: 'bad' },
  PLAGIARISM_FLAGGED: { label: 'Similarity flagged', tone: 'bad' },
  CLASSIFICATION_REVIEW: { label: 'Label review', tone: 'wait' },
  SHORTLIST_PENDING: { label: 'Shortlist pending', tone: 'wait' },
  IN_REVIEW: { label: 'In review', tone: 'ok' },
  AWAITING_DECISION: { label: 'Awaiting decision', tone: 'wait' },
  DESK_REJECTED: { label: 'Desk rejected', tone: 'bad' },
  DECIDED: { label: 'Decided', tone: 'ok' },
}

export function StatusBadge({ state }: { state: SubmissionState }) {
  const m = STATE_META[state]
  return <span className={`verdict verdict-${m.tone}`}>{m.label}</span>
}
export const stateLabel = (s: SubmissionState) => STATE_META[s].label

export const NEEDS_EDITOR: SubmissionState[] =
  ['SCOPE_FLAGGED', 'PLAGIARISM_FLAGGED', 'CLASSIFICATION_REVIEW', 'SHORTLIST_PENDING', 'AWAITING_DECISION']

// Authors see progress, not internal flags.
const AUTHOR_LABEL: Partial<Record<SubmissionState, string>> = {
  SCOPE_FLAGGED: 'With editor', PLAGIARISM_FLAGGED: 'With editor', CLASSIFICATION_REVIEW: 'With editor',
  SHORTLIST_PENDING: 'With editor', AWAITING_DECISION: 'Awaiting decision',
}
const OUTCOME = {
  accept: { label: 'Accepted', tone: 'ok' }, revise: { label: 'Revision requested', tone: 'wait' },
  reject: { label: 'Rejected', tone: 'bad' },
} as const
export const outcomeLabel = (d: keyof typeof OUTCOME) => OUTCOME[d].label

export function AuthorBadge({ state, decision }: { state: SubmissionState; decision?: keyof typeof OUTCOME }) {
  if (state === 'DECIDED' && decision) return <span className={`verdict verdict-${OUTCOME[decision].tone}`}>{OUTCOME[decision].label}</span>
  const label = AUTHOR_LABEL[state]
  return label ? <span className="verdict verdict-wait">{label}</span> : <StatusBadge state={state} />
}

// Pipeline stages from Fig. 1, and how far a given state has progressed.
const STAGES = ['Ingestion', 'Scope matcher', 'Plagiarism Agent', 'Classification Agent', 'Reviewer Agent', 'In review'] as const
const PROGRESS: Record<SubmissionState, number> = {
  SUBMITTED: 0, SCOPE_FLAGGED: 1, PLAGIARISM_FLAGGED: 2, CLASSIFICATION_REVIEW: 3,
  SHORTLIST_PENDING: 4, IN_REVIEW: 5, AWAITING_DECISION: 6, DESK_REJECTED: 1, DECIDED: 6,
}

export function Pipeline({ state, rejectedAt }: { state: SubmissionState; rejectedAt?: number }) {
  const done = state === 'DESK_REJECTED' ? rejectedAt ?? 1 : PROGRESS[state]
  return (
    <ol className="pipeline">
      {STAGES.map((name, i) => {
        const fail = state === 'DESK_REJECTED'
        const waiting = NEEDS_EDITOR.includes(state)
        const cls = i < done ? 'stage-done' : i === done ? (fail ? 'stage-fail' : 'stage-active') : 'stage-idle'
        const where = i < done ? 'Complete' : i === done ? (fail ? 'Rejected' : waiting ? 'With editor' : 'In progress') : 'Pending'
        return (
          <li key={name} className={`stage ${cls}`}>
            <span className="dot" />
            <span className="stage-name">{name}</span>
            <span className="stage-where">{where}</span>
          </li>
        )
      })}
    </ol>
  )
}

// A desk reject can come from the scope or the similarity gate.
export const rejectedStage = (runs: { stage: string }[]) => (runs.some((r) => r.stage === 'plagiarism') ? 2 : 1)

export function Empty({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return <div className="empty">{icon}<p>{children}</p></div>
}

export const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
export const fmtSize = (b: number) => (b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} KB`)
