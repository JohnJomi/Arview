import type { ReactNode } from 'react'
import { Check } from 'lucide-react'
import { BrandMark } from './ui'

// The sign-in layout, shared by the pages a person sees before they have a session.
export default function AuthFrame({ label, blurb, children }: { label: string; blurb: string; children: ReactNode }) {
  return (
    <div className="shell login">
      <section>
        <span className="brand"><BrandMark /> Journal Review</span>
        <h1>AI recommends.<br /><em>Editors decide.</em></h1>
        <p className="lede">A review workflow for the <span className="mark">Academy of Management Journal</span>.</p>
        <ul className="assurances section-gap">
          {['Manuscripts never leave our infrastructure for an external LLM', 'Every decision is recorded in an audit trail'].map((t) => (
            <li key={t}><Check className="tick" /> {t}</li>
          ))}
        </ul>
      </section>
      <section className="card card-lift">
        <span className="label label-accent">{label}</span>
        <p className="muted" style={{ fontSize: 'var(--t-small)', margin: '0.5rem 0 1.5rem' }}>{blurb}</p>
        {children}
      </section>
    </div>
  )
}
