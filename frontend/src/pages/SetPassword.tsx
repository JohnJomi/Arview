import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { setPassword } from '../lib/api'
import { homeFor, useAuth } from '../lib/auth'
import AuthFrame from '../components/AuthFrame'
import PasswordField, { MIN_PASSWORD } from './PasswordFields'

// Opened from an invitation or reset link: /set-password?token=...
export default function SetPassword() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [password, setPw] = useState('')
  const [again, setAgain] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { signIn } = useAuth()
  const nav = useNavigate()
  const mismatch = again !== '' && again !== password

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setError(''); setBusy(true)
    try {
      const u = await setPassword(token, password)
      signIn(u)
      nav(homeFor(u.role), { replace: true })
    } catch (err) {
      setError((err as Error).message)
    } finally { setBusy(false) }
  }

  if (!token) {
    return (
      <AuthFrame label="Set your password" blurb="This page needs the link from your invitation.">
        <p className="error-text" role="alert">The link is incomplete. Open it again from the message you were sent, or ask the editorial office for a new one.</p>
        <Link to="/login">Back to sign in</Link>
      </AuthFrame>
    )
  }
  return (
    <AuthFrame label="Set your password" blurb="Choose a password to finish setting up your account. The link works once.">
      <form onSubmit={onSubmit} noValidate>
        <PasswordField id="pw" label="New password" value={password} onChange={setPw} />
        <PasswordField id="pw2" label="Repeat the password" value={again} onChange={setAgain} />
        {mismatch && <p className="error-text" role="alert">The two passwords differ.</p>}
        {error && <p className="error-text" role="alert">{error}</p>}
        <button className="btn btn-accent btn-lg btn-block" disabled={busy || password.length < MIN_PASSWORD || password !== again}>
          {busy ? 'Saving…' : <>Save and sign in <ArrowRight size={17} /></>}
        </button>
      </form>
    </AuthFrame>
  )
}
