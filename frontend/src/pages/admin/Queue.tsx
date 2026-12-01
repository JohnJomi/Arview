import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Inbox } from 'lucide-react'
import { getSubmissions, userById } from '../../lib/api'
import type { Submission, SubmissionState } from '../../data/seed'
import { Empty, StatusBadge, fmtDate } from '../../components/ui'

const QUEUES: { state: SubmissionState; label: string }[] = [
  { state: 'SCOPE_FLAGGED', label: 'Scope flags' },
  { state: 'PLAGIARISM_FLAGGED', label: 'Similarity reports' },
  { state: 'CLASSIFICATION_REVIEW', label: 'Label corrections' },
  { state: 'SHORTLIST_PENDING', label: 'Shortlists' },
  { state: 'AWAITING_DECISION', label: 'Final decisions' },
]

export default function Queue() {
  const [subs, setSubs] = useState<Submission[] | null>(null)
  const [tab, setTab] = useState<SubmissionState | null>(null)
  const [error, setError] = useState('')

  useEffect(() => { getSubmissions().then(setSubs).catch((e: Error) => setError(e.message)) }, [])

  const count = (s: SubmissionState) => subs?.filter((x) => x.state === s).length ?? 0
  const active = tab ?? QUEUES.find((q) => count(q.state))?.state ?? QUEUES[0].state
  const rows = subs?.filter((s) => s.state === active) ?? []

  return (
    <>
      <div className="app-head">
        <span className="label">— Editor oversight</span>
        <h1>Editor queue</h1>
      </div>
      <div className="tabs queue-tabs" role="tablist">
        {QUEUES.map((q) => (
          <button key={q.state} role="tab" aria-selected={active === q.state} onClick={() => setTab(q.state)}>
            {q.label} ({count(q.state)})
          </button>
        ))}
      </div>
      <section className="card">
        {error ? <p className="error-text" role="alert">{error}</p> : subs === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
          <Empty icon={<Inbox />}>Nothing is waiting here.</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Title</th><th>Agent recommendation</th><th>Submitted</th><th>Status</th></tr></thead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <div className="cell-title"><Link to={`/admin/articles/${s.id}`}>{s.title}</Link></div>
                      <div className="cell-sub">{userById(s.authorId)?.name}</div>
                    </td>
                    <td className="wrap">{s.runs[s.runs.length - 1]?.summary}</td>
                    <td>{fmtDate(s.createdAt)}</td>
                    <td><StatusBadge state={s.state} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  )
}
