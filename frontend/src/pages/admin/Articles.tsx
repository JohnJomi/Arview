import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileText } from 'lucide-react'
import { getSubmissions, userById } from '../../lib/api'
import type { Submission } from '../../data/seed'
import { Empty, NEEDS_EDITOR, StatusBadge, fmtDate, fmtSize } from '../../components/ui'

type Filter = 'all' | 'active' | 'flagged' | 'review'
const FILTERS: { id: Filter; label: string; test: (s: Submission) => boolean }[] = [
  { id: 'all', label: 'All', test: () => true },
  { id: 'active', label: 'Needs editor', test: (s) => NEEDS_EDITOR.includes(s.state) },
  { id: 'flagged', label: 'Flagged / rejected', test: (s) => ['SCOPE_FLAGGED', 'PLAGIARISM_FLAGGED', 'DESK_REJECTED'].includes(s.state) },
  { id: 'review', label: 'In review', test: (s) => ['IN_REVIEW', 'AWAITING_DECISION', 'DECIDED'].includes(s.state) },
]

export default function Articles() {
  const [subs, setSubs] = useState<Submission[] | null>(null)
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [error, setError] = useState('')
  const nav = useNavigate()

  useEffect(() => { getSubmissions().then(setSubs).catch((e: Error) => setError(e.message)) }, [])

  const rows = useMemo(() => {
    const f = FILTERS.find((x) => x.id === filter)!
    const needle = q.toLowerCase()
    return (subs ?? []).filter(f.test).filter((s) =>
      !needle || s.title.toLowerCase().includes(needle) || (userById(s.authorId)?.name ?? '').toLowerCase().includes(needle))
  }, [subs, q, filter])

  return (
    <>
      <div className="app-head">
        <span className="label">— Admin console</span>
        <h1>Articles</h1>
      </div>

      <section className="card">
        <div className="toolbar">
          <div className="tabs" role="tablist">
            {FILTERS.map((f) => (
              <button key={f.id} role="tab" aria-selected={filter === f.id} onClick={() => setFilter(f.id)}>{f.label}</button>
            ))}
          </div>
          <input type="text" placeholder="Search title or author" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>

        {error ? <p className="error-text" role="alert">{error}</p> : subs === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
          <Empty icon={<FileText />}>No articles match this view.</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Title</th><th>Author</th><th>File</th><th>Submitted</th><th>Status</th></tr></thead>
              <tbody>
                {rows.map((s) => {
                  const a = userById(s.authorId)
                  return (
                    <tr key={s.id} className="clickable" onClick={() => nav(`/admin/articles/${s.id}`)}>
                      <td><div className="cell-title"><Link to={`/admin/articles/${s.id}`}>{s.title}</Link></div></td>
                      <td>{a?.name ?? '—'}<div className="cell-sub">{a?.institution}</div></td>
                      <td className="cell-sub">{fmtSize(s.fileSize)}</td>
                      <td>{fmtDate(s.createdAt)}</td>
                      <td><StatusBadge state={s.state} /></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

    </>
  )
}
