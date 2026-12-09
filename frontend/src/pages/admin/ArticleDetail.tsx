import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { decide, downloadManuscript, finalDecision, getSubmission, getTaxonomy, respondAssignment, submissionPdfPath, userById } from '../../lib/api'
import { RECOMMENDATION_LABEL } from '../../data/seed'
import type { Stage, Submission, SubmissionState } from '../../data/seed'
import { Pipeline, StatusBadge, fmtDate, fmtSize, rejectedStage } from '../../components/ui'

const GATE: Partial<Record<SubmissionState, Stage>> = {
  SCOPE_FLAGGED: 'scope', PLAGIARISM_FLAGGED: 'plagiarism',
  CLASSIFICATION_REVIEW: 'classification', SHORTLIST_PENDING: 'reviewers',
}

export default function ArticleDetail() {
  const { id = '' } = useParams()
  const [sub, setSub] = useState<Submission | null>(null)
  const [reason, setReason] = useState('')
  const [domains, setDomains] = useState<string[]>([])
  const [taxonomy, setTaxonomy] = useState<string[]>([])
  const [picked, setPicked] = useState<string[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [downloadError, setDownloadError] = useState('')

  function show(s: Submission) {
    setSub(s)
    setDomains(s.labels?.subdomains ?? [])
    setPicked(s.shortlist.slice(0, 3).map((c) => c.id))
  }
  useEffect(() => { getSubmission(id).then(show).catch((e: Error) => setError(e.message)) }, [id])
  useEffect(() => { getTaxonomy().then((t) => setTaxonomy(t.subdomains)).catch((e: Error) => setError(e.message)) }, [])
  // A paper classified before the subdomain list changed can hold labels the checklist no longer offers.
  // Drop them once both requests are in, so the editor can neither be blocked by nor save a stale label.
  useEffect(() => {
    if (taxonomy.length) setDomains((d) => (d.every((x) => taxonomy.includes(x)) ? d : d.filter((x) => taxonomy.includes(x))))
  }, [taxonomy, sub])

  async function act(call: () => Promise<Submission>) {
    setBusy(true); setError('')
    try { show(await call()); setReason('') }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  if (!sub) return <p className={error ? 'error-text' : 'muted'}>{error || 'Loading…'}</p>

  const gate = GATE[sub.state]
  const isFlag = gate === 'scope' || gate === 'plagiarism'
  const noReason = !reason.trim()
  // Approval stays off until the subdomain list has loaded and every selected label is on it.
  const labelsValid = taxonomy.length > 0 && domains.length > 0 && domains.every((x) => taxonomy.includes(x))

  return (
    <>
      <div className="app-head">
        <Link to="/admin/queue" className="label">← Editor queue</Link>
        <h1>{sub.title}</h1>
        <StatusBadge state={sub.state} />
      </div>

      <div className="work">
        <div className="stack">
          <section className="card">
            <p className="cell-sub">
              {userById(sub.authorId)?.name} · {sub.institution} · {fmtDate(sub.createdAt)} · {sub.fileName} ({fmtSize(sub.fileSize)})
            </p>
            <p className="muted" style={{ fontSize: 'var(--t-small)', marginTop: '0.75rem' }}>{sub.abstract}</p>
            <button className="btn btn-ghost btn-sm" style={{ marginTop: '0.75rem' }} disabled={busy}
              onClick={() => { setDownloadError(''); downloadManuscript(submissionPdfPath(sub.id)).catch((e: Error) => setDownloadError(e.message)) }}>Download PDF</button>
            {downloadError && <p className="error-text" role="alert">{downloadError}</p>}
          </section>

          {sub.runs.map((r, i) => (
            <section className="card" key={i}>
              <div className="run-head">
                <h3>{r.stage}</h3>
                <span className={`verdict verdict-${r.flagged ? 'wait' : 'ok'}`}>{r.flagged ? 'Escalated' : 'Passed'}</span>
              </div>
              <p>{r.summary}{r.score !== null && <> · {r.stage === 'scope' ? `checks passed ${Math.round(r.score * 100)}%` : `score ${r.score}`}</>}</p>
              <ul className="evidence">{r.evidence.map((e) => <li key={e}>{e}</li>)}</ul>
              <div className="chips">{r.tools.map((t) => <span className="chip" key={t}>{t}</span>)}</div>
              <p className="cell-sub" style={{ marginTop: '0.5rem' }}>{r.modelVersion}{r.stage !== 'scope' && ' (simulated score)'}</p>
            </section>
          ))}

          {(gate || sub.state === 'AWAITING_DECISION') && (
            <section className="card">
              <div className="run-head"><h3>Your decision</h3></div>

              {gate === 'classification' && (
                <fieldset className="field" style={{ border: 0, padding: 0 }}>
                  <legend>Subdomains</legend>
                  {sub.labels?.needsManual
                    ? <p className="error-text" role="status">The model was not confident, so nothing is filled in. Choose the subdomain yourself.{sub.labels.suggested?.length ? <> Its best guess was: {sub.labels.suggested.join(', ')}.</> : null}</p>
                    : <p className="cell-sub">Suggested by the model; change them if they are wrong.</p>}
                  {taxonomy.map((name) => (
                    <label className="check" key={name} style={{ marginBlock: '0.4rem' }}>
                      <input type="checkbox" checked={domains.includes(name)}
                        onChange={(e) => setDomains(e.target.checked ? [...domains, name] : domains.filter((d) => d !== name))} />
                      <span>{name}</span>
                    </label>
                  ))}
                </fieldset>
              )}

              {gate === 'reviewers' && <p className="cell-sub">The first two selected, by rank, are invited now. Any others are backups, invited if someone declines.</p>}

              {gate === 'reviewers' && sub.shortlist.map((c) => (
                <label className="check" key={c.id} style={{ marginBlock: '0.6rem' }}>
                  <input type="checkbox" checked={picked.includes(c.id)}
                    onChange={(e) => setPicked(e.target.checked ? [...picked, c.id] : picked.filter((p) => p !== c.id))} />
                  <span><strong>{c.name}</strong> · {c.institution} · match {c.score} · load {c.workload}<br />{c.domains.join(', ')}</span>
                </label>
              ))}

              <div className="field">
                <label htmlFor="reason">Reason (recorded in the audit log)</label>
                <textarea id="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
              </div>
              {error && <p className="error-text" role="alert">{error}</p>}

              <div className="actions">
                {gate && isFlag && <>
                  <button className="btn btn-accent" disabled={busy || noReason} onClick={() => act(() => decide(sub.id, gate, { action: 'override', reason }))}>Override and continue</button>
                  <button className="btn btn-ghost" disabled={busy || noReason} onClick={() => act(() => decide(sub.id, gate, { action: 'approve', reason }))}>Confirm desk reject</button>
                </>}
                {gate === 'classification' && (
                  <button className="btn btn-accent" disabled={busy || !labelsValid}
                    onClick={() => act(() => decide(sub.id, gate, { action: 'approve', reason, subdomains: domains }))}>Accept labels</button>
                )}
                {gate === 'reviewers' && (
                  <button className="btn btn-accent" disabled={busy || !picked.length}
                    onClick={() => act(() => decide(sub.id, gate, { action: 'approve', reason, reviewerIds: picked }))}>Approve shortlist and invite</button>
                )}
                {gate && <button className="btn btn-ghost" disabled={busy || noReason} onClick={() => act(() => decide(sub.id, gate, { action: 'rerun', reason }))}>Re-run stage</button>}
                {sub.state === 'AWAITING_DECISION' && (['accept', 'revise', 'reject'] as const).map((d) => (
                  <button key={d} className="btn btn-ghost" disabled={busy || noReason} onClick={() => act(() => finalDecision(sub.id, d, reason))}>{d[0].toUpperCase() + d.slice(1)}</button>
                ))}
              </div>
            </section>
          )}

          {sub.assignments.length > 0 && (
            <section className="card">
              <div className="run-head"><h3>Review status</h3></div>
              <p className="cell-sub">Reviewers with a portal account respond and submit reports there; the buttons simulate the others, without a report. At most two are invited first; a decline invites the next.</p>
              {!gate && sub.state !== 'AWAITING_DECISION' && error && <p className="error-text" role="alert">{error}</p>}
              {sub.assignments.map((a) => (
                <div key={a.reviewerId}>
                <div className="run-head" style={{ marginTop: '0.8rem' }}>
                  <span><strong>{a.name}</strong> · {a.status}</span>
                  {sub.state === 'IN_REVIEW' && <span className="actions" style={{ marginTop: 0 }}>
                    {a.status === 'invited' && <>
                      <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act(() => respondAssignment(sub.id, a.reviewerId, 'accepted'))}>Accept</button>
                      <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act(() => respondAssignment(sub.id, a.reviewerId, 'declined'))}>Decline</button>
                    </>}
                    {a.status === 'accepted' && <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act(() => respondAssignment(sub.id, a.reviewerId, 'completed'))}>Simulate completion</button>}
                  </span>}
                </div>
                {a.report ? (
                  <div className="report" style={{ fontSize: 'var(--t-small)', marginTop: '0.4rem' }}>
                    <p><strong>Recommends:</strong> {RECOMMENDATION_LABEL[a.report.recommendation]}</p>
                    <p><strong>To the author:</strong> {a.report.commentsToAuthor}</p>
                    {a.report.commentsToEditor && <p><strong>Confidential, to the editor:</strong> {a.report.commentsToEditor}</p>}
                  </div>
                ) : a.status === 'completed' && <p className="cell-sub">Simulated completion: no report.</p>}
                </div>
              ))}
            </section>
          )}
        </div>

        <aside className="aside">
          <div className="aside-card">
            <h3>Pipeline</h3>
            <Pipeline state={sub.state} rejectedAt={rejectedStage(sub.runs)} />
            {sub.decision && <p>Decision: <strong>{sub.decision}</strong></p>}
          </div>
          <div className="aside-card">
            <h3>Audit trail</h3>
            <ul className="audit">
              {[...sub.audit].reverse().map((a, i) => (
                <li key={i}><strong>{a.actor}</strong> · {a.event}
                  {a.detail && <div className="cell-sub">{a.detail}</div>}
                  <div className="cell-sub">{new Date(a.ts).toLocaleString('en-GB')}</div>
                </li>
              ))}
            </ul>
          </div>
        </aside>
      </div>
    </>
  )
}
