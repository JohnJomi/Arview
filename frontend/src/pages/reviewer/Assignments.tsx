import { useEffect, useState } from 'react'
import { ClipboardList } from 'lucide-react'
import { getMyAssignments, respondAsReviewer } from '../../lib/api'
import type { ReviewAssignment } from '../../data/seed'
import { Empty, fmtDate } from '../../components/ui'

const STATUS: Record<ReviewAssignment['status'], string> = {
  invited: 'Invitation pending', accepted: 'In progress', declined: 'Declined', completed: 'Report submitted',
}

export default function Assignments() {
  const [items, setItems] = useState<ReviewAssignment[] | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    getMyAssignments().then((a) => { setItems(a); setSelected(a[0]?.id ?? null) })
      .catch((e: Error) => setError(e.message))
  }, [])

  const active = items?.find((a) => a.id === selected)

  async function respond(status: 'accepted' | 'declined' | 'completed') {
    if (!active) return
    setBusy(true); setError('')
    try {
      const updated = await respondAsReviewer(active.id, status)
      setItems((xs) => xs!.map((x) => (x.id === updated.id ? updated : x)))
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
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
                    <tr key={a.id} className={`clickable ${a.id === selected ? 'selected' : ''}`} onClick={() => setSelected(a.id)}>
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
                {error && items !== null && <p className="error-text" role="alert">{error}</p>}
                {active.open && active.status === 'invited' && (
                  <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
                    <button className="btn btn-accent" disabled={busy} onClick={() => respond('accepted')}>Accept</button>
                    <button className="btn" disabled={busy} onClick={() => respond('declined')}>Decline</button>
                  </div>
                )}
                {active.open && active.status === 'accepted' && (
                  <button className="btn btn-accent" style={{ marginTop: 12 }} disabled={busy} onClick={() => respond('completed')}>Mark review complete</button>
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
