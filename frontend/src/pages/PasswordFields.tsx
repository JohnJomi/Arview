import { useState } from 'react'

export const MIN_PASSWORD = 10

// A new-password field with a show/hide toggle and the rule, so the server's 422 is rarely the first a person hears of it.
export default function PasswordField({ id, label, value, onChange, autoComplete = 'new-password' }: {
  id: string; label: string; value: string; onChange: (v: string) => void; autoComplete?: string
}) {
  const [show, setShow] = useState(false)
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="input-row">
        <input id={id} type={show ? 'text' : 'password'} autoComplete={autoComplete} value={value}
          onChange={(e) => onChange(e.target.value)} maxLength={128} />
        <button type="button" className="reveal" onClick={() => setShow((s) => !s)}>{show ? 'Hide' : 'Show'}</button>
      </div>
      <p className="field-note">At least {MIN_PASSWORD} characters. A few random words make a strong one.</p>
    </div>
  )
}
