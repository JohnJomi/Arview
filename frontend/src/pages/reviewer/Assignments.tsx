import { useEffect, useState } from 'react'
import { ClipboardList, Download } from 'lucide-react'
import { downloadManuscript, getMyAssignments, respondAsReviewer, reviewerPdfPath, submitReport } from '../../lib/api'
import { RECOMMENDATION_LABEL } from '../../data/seed'
import type { Recommendation, ReviewAssignment } from '../../data/seed'
import { Empty, fmtDate } from '../../components/ui'

const STATUS: Record<ReviewAssignment['status'], string> = {
  invited: 'Invitation pending', accepted: 'In progress', declined: 'Declined', completed: 'Report submitted',
}

export default function Assignments() {
  const [items, setItems] = useState<ReviewAssignment[] | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [recommendation, setRecommendation] = useState<Recommendation | ''>('')
  const [toAuthor, setToAuthor] = useState('')
  const [toEditor, setToEditor] = useState('')

  useEffect(() => {
    getMyAssignments().then((a) => { setItems(a); setSelected(a[0]?.id ?? null) })
      .catch((e: Error) => setError(e.message))
  }, [])

  const active = items?.find((a) => a.id === selected)
  // A draft belongs to one paper: start afresh when another is selected.
  useEffect(() => { setRecommendation(''); setToAuthor(''); setToEditor(''); setError('') }, [selected])

  async function act(call: () => Promise<ReviewAssignment | void>) {
    setBusy(true); setError('')
    try {
      const updated = await call()
      if (updated) setItems((xs) => xs!.map((x) => (x.id === updated.id ? updated : x)))
      return true
    } catch (e) { setError((e as Error).message); return false } finally { setBusy(false) }
  }

  const respond = (status: 'accepted' | 'declined') => active && act(() => respondAsReviewer(active.id, status))

  async function sendReport() {
    if (!active || !recommendation) return
    if (await act(() => submitReport(active.id, { recommendation, commentsToAuthor: toAuthor, commentsToEditor: toEditor }))) {
      setRecommendation(''); setToAuthor(''); setToEditor('')
    }
  }

  return (
    <>
      <div className="app-head">
        <span className="label">— Reviewer portal</span>
        <h1>Assignments</h1>
      </div>

      <div className="work">
        <section className="card">
          {items === null ? (error ? <p className="error-text" role="alert">{error}</p> : <p className="muted">Loading…</p>) : items.length === 0 ? (
            <Empty icon={<ClipboardList />}>No manuscripts assigned to you yet. They appear here once the editor sends an invitation.</Empty>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Manuscript</th><th>Submitted</th><th>Status</th></tr></thead>
                <tbody>
                  {items.map((a) => (
                    <tr key={a.id} className={`clickable ${a.id === selected ? 'selected' : ''}`} onClick={() => !busy && setSelected(a.id)}>
                      <td><div className="cell-title">{a.title}</div><div className="cell-sub">{a.subdomains.join(' · ') || '—'}</div></td>
                      <td>{fmtDate(a.createdAt)}</td>
                      <td>{STATUS[a.status]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <aside className="aside">
          <div className="aside-card">
            <h3>{active ? active.title : 'Manuscript'}</h3>
            {active ? (
              <>
                <p className="muted" style={{ fontSize: '0.8125rem' }}>{active.abstract}</p>
                {active.keywords.length > 0 && <p className="muted" style={{ fontSize: '0.8125rem' }}>Keywords: {active.keywords.join(', ')}</p>}
                <p style={{ fontSize: '0.8125rem' }}><strong>Status:</strong> {STATUS[active.status]}</p>
                {active.hasPdf && (active.status === 'accepted' || active.status === 'completed') && (
                  <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act(() => downloadManuscript(reviewerPdfPath(active.id)))}>
                    <Download size={15} /> Download manuscript (PDF)
                  </button>
                )}
                {!active.hasPdf && active.status === 'accepted' && <p className="cell-sub">No PDF is stored for this demo paper.</p>}
                {error && items !== null && <p className="error-text" role="alert">{error}</p>}
                {active.open && active.status === 'invited' && (
                  <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
                    <button className="btn btn-accent" disabled={busy} onClick={() => respond('accepted')}>Accept</button>
                    <button className="btn" disabled={busy} onClick={() => respond('declined')}>Decline</button>
                  </div>
                )}
                {active.open && active.status === 'accepted' && (
                  <form style={{ marginTop: 12 }} onSubmit={(e) => { e.preventDefault(); sendReport() }}>
                    <h3>Your report</h3>
                    <div className="field">
                      <label htmlFor="recommendation">Recommendation</label>
                      <select id="recommendation" className="select" value={recommendation} onChange={(e) => setRecommendation(e.target.value as Recommendation)}>
                        <option value="">Choose…</option>
                        {Object.entries(RECOMMENDATION_LABEL).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="to-author">Comments to the author</label>
                      <textarea id="to-author" value={toAuthor} onChange={(e) => setToAuthor(e.target.value)} />
                    </div>
                    <div className="field">
                      <label htmlFor="to-editor">Confidential comments to the editor (optional)</label>
                      <textarea id="to-editor" value={toEditor} onChange={(e) => setToEditor(e.target.value)} />
                    </div>
                    <button type="submit" className="btn btn-accent" disabled={busy || !recommendation || !toAuthor.trim()}>Submit report</button>
                    <p className="cell-sub" style={{ marginTop: 8 }}>A report can't be changed once submitted.</p>
                  </form>
                )}
                {active.report && (
                  <div style={{ marginTop: 12, fontSize: '0.8125rem' }}>
                    <h3>Your report</h3>
                    <p><strong>Recommendation:</strong> {RECOMMENDATION_LABEL[active.report.recommendation]}</p>
                    <p><strong>To the author:</strong> {active.report.commentsToAuthor}</p>
                    {active.report.commentsToEditor && <p><strong>To the editor (confidential):</strong> {active.report.commentsToEditor}</p>}
                  </div>
                )}
              </>
            ) : <p className="muted" style={{ fontSize: 'var(--t-small)' }}>Select an assignment to see the abstract.</p>}
          </div>
          <div className="aside-card">
            <h3>Double-blind</h3>
            <p className="muted" style={{ fontSize: '0.8125rem' }}>Author names and affiliations are hidden from reviewers.</p>
          </div>
        </aside>
      </div>
    </>
  )
}
