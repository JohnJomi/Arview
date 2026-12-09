import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { register } from '../lib/api'
import { homeFor, useAuth } from '../lib/auth'
import AuthFrame from '../components/AuthFrame'
import PasswordField, { MIN_PASSWORD } from './PasswordFields'

export default function Register() {
  const [form, setForm] = useState({ name: '', email: '', institution: '', password: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { signIn } = useAuth()
  const nav = useNavigate()
  const set = (k: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [k]: v }))
  const ready = form.name.trim() && form.email.trim() && form.institution.trim() && form.password.length >= MIN_PASSWORD

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setError(''); setBusy(true)
    try {
      const u = await register(form)
      signIn(u)
      nav(homeFor(u.role), { replace: true })
    } catch (err) {
      setError((err as Error).message)
    } finally { setBusy(false) }
  }

  return (
    <AuthFrame label="Author sign up" blurb="Create an account to submit manuscripts and follow their progress. Reviewers are invited by the editorial office.">
      <form onSubmit={onSubmit} noValidate>
        <div className="field"><label htmlFor="name">Full name</label>
          <input id="name" type="text" autoComplete="name" value={form.name} onChange={(e) => set('name')(e.target.value)} maxLength={200} /></div>
        <div className="field"><label htmlFor="email">Email</label>
          <input id="email" type="text" autoComplete="username" value={form.email} onChange={(e) => set('email')(e.target.value)} maxLength={320} /></div>
        <div className="field"><label htmlFor="institution">Institution</label>
          <input id="institution" type="text" autoComplete="organization" value={form.institution} onChange={(e) => set('institution')(e.target.value)} maxLength={300} /></div>
        <PasswordField id="pw" label="Password" value={form.password} onChange={set('password')} />
        {error && <p className="error-text" role="alert">{error}</p>}
        <button className="btn btn-accent btn-lg btn-block" disabled={busy || !ready}>
          {busy ? 'Creating account…' : <>Create account <ArrowRight size={17} /></>}
        </button>
      </form>
      <div className="demo-creds">Already have an account? <Link to="/login">Sign in</Link></div>
    </AuthFrame>
  )
}
