import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { deactivateUser, inviteUser, listUsers, newLink, reactivateUser } from '../../lib/api'
import type { AdminUser, Invitation } from '../../lib/api'
import type { Role } from '../../data/seed'
import { fmtDate } from '../../components/ui'

type Filter = 'all' | Role
const ROLE_LABEL: Record<Role, string> = { author: 'Author', reviewer: 'Reviewer', admin: 'Admin' }
const EMPTY = { name: '', email: '', institution: '', role: 'reviewer' as Role, domains: '', cap: 4 }

export default function Users() {
  const [users, setUsers] = useState<AdminUser[]>([])
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState(EMPTY)
  const [open, setOpen] = useState(false)
  // The link is shown once, right after it is made: the server keeps only a hash of it.
  const [shown, setShown] = useState<{ name: string; invitation: Invitation } | null>(null)
  const [copied, setCopied] = useState(false)

  const refresh = () => listUsers().then(setUsers).catch((e: Error) => setError(e.message))
  useEffect(() => { refresh() }, [])

  const rows = useMemo(() => {
    const n = q.toLowerCase()
    return users.filter((u) => filter === 'all' || u.role === filter)
      .filter((u) => !n || u.name.toLowerCase().includes(n) || u.email.toLowerCase().includes(n))
  }, [users, q, filter])

  async function run(call: () => Promise<unknown>) {
    setBusy(true); setError('')
    try { await call(); await refresh() }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function show(name: string, invitation: Invitation) { setShown({ name, invitation }); setCopied(false) }
  const fullLink = (i: Invitation) => `${window.location.origin}${i.link}`

  function onInvite(e: FormEvent) {
    e.preventDefault()
    run(async () => {
      const invitation = await inviteUser({
        name: form.name, email: form.email, institution: form.institution, role: form.role, cap: form.cap,
        domains: form.domains.split(',').map((d) => d.trim()).filter(Boolean),
      })
      show(form.name, invitation)
      setForm(EMPTY); setOpen(false)
    })
  }

  const status = (u: AdminUser) => (!u.active ? 'Deactivated' : u.pending ? 'Invited' : 'Active')

  return (
    <>
      <div className="app-head">
        <span className="label">— Admin console</span>
        <h1>Users</h1>
      </div>

      {shown && (
        <section className="card" role="status" style={{ marginBottom: '1rem' }}>
          <div className="run-head"><h3>Link for {shown.name}</h3></div>
          <p className="muted" style={{ fontSize: 'var(--t-small)' }}>
            Send this to them yourself; no e-mail goes out yet. It works once, for {shown.invitation.expiresInHours} hours, and this is the only time it is shown.
          </p>
          <div className="input-row" style={{ marginTop: '0.75rem' }}>
            <input readOnly aria-label="Set-password link" value={fullLink(shown.invitation)} onFocus={(e) => e.currentTarget.select()} />
            <button type="button" className="btn btn-ghost" onClick={() => { navigator.clipboard?.writeText(fullLink(shown.invitation)); setCopied(true) }}>
              {copied ? 'Copied' : 'Copy'}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setShown(null)}>Done</button>
          </div>
        </section>
      )}

      <section className="card">
        <div className="toolbar">
          <div className="tabs" role="tablist">
            {(['all', 'author', 'reviewer', 'admin'] as Filter[]).map((f) => (
              <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)}>
                {f === 'all' ? 'All' : `${ROLE_LABEL[f]}s`}
              </button>
            ))}
          </div>
          <input type="text" placeholder="Search name or email" value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="button" className="btn btn-accent btn-sm" onClick={() => setOpen((o) => !o)}>{open ? 'Cancel' : 'Invite user'}</button>
        </div>

        {open && (
          <form onSubmit={onInvite} noValidate style={{ margin: '1rem 0 1.5rem' }}>
            <div className="field"><label htmlFor="iname">Full name</label>
              <input id="iname" type="text" value={form.name} maxLength={200} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
            <div className="field"><label htmlFor="iemail">Email</label>
              <input id="iemail" type="text" value={form.email} maxLength={320} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <div className="field"><label htmlFor="iinst">Institution</label>
              <input id="iinst" type="text" value={form.institution} maxLength={300} onChange={(e) => setForm({ ...form, institution: e.target.value })} /></div>
            <div className="field"><label htmlFor="irole">Role</label>
              <select id="irole" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
                <option value="reviewer">Reviewer</option><option value="admin">Admin</option><option value="author">Author</option>
              </select></div>
            {form.role === 'reviewer' && <>
              <div className="field"><label htmlFor="idom">Areas of expertise</label>
                <input id="idom" type="text" value={form.domains} onChange={(e) => setForm({ ...form, domains: e.target.value })} />
                <p className="field-note">Comma-separated. Use the subdomain names so shortlists can match them.</p></div>
              <div className="field"><label htmlFor="icap">Most papers at once</label>
                <input id="icap" type="number" min={1} max={20} value={form.cap} onChange={(e) => setForm({ ...form, cap: Number(e.target.value) || 1 })} /></div>
            </>}
            <button className="btn btn-accent" disabled={busy || !form.name.trim() || !form.email.trim() || !form.institution.trim() || (form.role === 'reviewer' && !form.domains.trim())}>
              Create account and link
            </button>
          </form>
        )}

        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="table-wrap">
          <table>
            <thead><tr><th>Name</th><th>Role</th><th>Institution</th><th>Status</th><th>Submissions</th><th>Joined</th><th></th></tr></thead>
            <tbody>
              {rows.map((u) => (
                <tr key={u.id}>
                  <td><strong>{u.name}</strong><div className="cell-sub">{u.email}</div></td>
                  <td><span className="chip">{ROLE_LABEL[u.role]}</span></td>
                  <td>{u.institution}</td>
                  <td>{status(u)}</td>
                  <td>{u.role === 'author' ? u.submissions : '—'}</td>
                  <td>{fmtDate(u.joined)}</td>
                  <td style={{ whiteSpace: 'nowrap' }}>
                    {u.active && <button className="btn btn-ghost btn-sm" disabled={busy}
                      onClick={() => run(async () => show(u.name, await newLink(u.id)))}>{u.pending ? 'New invite link' : 'Reset link'}</button>}{' '}
                    {u.active
                      ? <button className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Deactivate ${u.name}`}
                          onClick={() => { if (window.confirm(`Deactivate ${u.name}? They are signed out and cannot sign in until you reactivate them.`)) run(() => deactivateUser(u.id)) }}>Deactivate</button>
                      : <button className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Reactivate ${u.name}`}
                          onClick={() => run(() => reactivateUser(u.id))}>Reactivate</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}
