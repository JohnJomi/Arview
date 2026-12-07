import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { FileText, Plus } from 'lucide-react'
import type { AuthorSubmission } from '../../data/seed'
import { getMySubmissions } from '../../lib/api'
import { Empty, AuthorBadge, Pipeline, fmtDate, fmtSize, outcomeLabel, rejectedStage } from '../../components/ui'

export default function MySubmissions() {
  const [subs, setSubs] = useState<AuthorSubmission[] | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    getMySubmissions().then((s) => { setSubs(s); setSelected(s[0]?.id ?? null) })
      .catch((e: Error) => setError(e.message))
  }, [])

  const active = subs?.find((s) => s.id === selected)

  return (
    <>
      <div className="app-head">
        <span className="label">— Author workspace</span>
        <div className="toolbar" style={{ marginBottom: 0 }}>
          <h1>My submissions</h1>
          <Link to="/author/submit" className="btn btn-accent"><Plus size={17} /> New submission</Link>
        </div>
      </div>

      <div className="work">
        <section className="card">
          {error ? <p className="error-text" role="alert">{error}</p> : subs === null ? <p className="muted">Loading…</p> : subs.length === 0 ? (
            <Empty icon={<FileText />}>You haven't submitted anything yet. Upload your first manuscript to get started.</Empty>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Manuscript</th><th>Submitted</th><th>Status</th></tr></thead>
                <tbody>
                  {subs.map((s) => (
                    <tr key={s.id} className={`clickable ${s.id === selected ? 'selected' : ''}`} onClick={() => setSelected(s.id)}>
                      <td><div className="cell-title">{s.title}</div><div className="cell-sub">{s.fileName} · {fmtSize(s.fileSize)}</div></td>
                      <td>{fmtDate(s.createdAt)}</td>
                      <td><AuthorBadge state={s.state} decision={s.decision} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <aside className="aside">
          <div className="aside-card">
            <h3>Pipeline progress</h3>
            {active ? <Pipeline state={active.state} rejectedAt={rejectedStage(active.runs)} /> : <p className="muted" style={{ fontSize: 'var(--t-small)' }}>Select a submission to see its progress.</p>}
          </div>
          {active && active.state === 'DECIDED' && active.decision && (
            <div className="aside-card">
              <h3>Decision: {outcomeLabel(active.decision)}</h3>
              {active.reviews.length === 0 ? <p className="muted" style={{ fontSize: '0.8125rem' }}>No reviewer comments were recorded.</p>
                : active.reviews.map((r, i) => (
                  <div key={i} style={{ fontSize: '0.8125rem', marginTop: '0.6rem' }}>
                    <strong>Reviewer {i + 1}</strong>
                    <p className="muted" style={{ whiteSpace: 'pre-wrap' }}>{r.commentsToAuthor}</p>
                  </div>
                ))}
            </div>
          )}
          <div className="aside-card">
            <h3>How review works</h3>
            <p className="muted" style={{ fontSize: '0.8125rem' }}>
              Each manuscript is screened for scope, similarity and subdomain by local models.
              An editor confirms every step before it goes to reviewers.
            </p>
          </div>
        </aside>
      </div>
    </>
  )
}
