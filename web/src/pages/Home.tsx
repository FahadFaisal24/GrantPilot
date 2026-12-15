import { useState } from 'react'
import { api, savedCases, STATIC } from '../api'
import { go } from '../nav'
import { ErrorBox, Spinner } from '../components/ui'
import { fmtDate } from '../labels'

export default function Home() {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [cases, setCases] = useState(savedCases.list())

  async function open(p: Promise<{ id: string; profile: { display_name: string } }>, label: string) {
    setBusy(label); setError(null)
    try {
      const c = await p
      savedCases.add({ id: c.id, name: c.profile.display_name, savedAt: new Date().toISOString() })
      go(`/case/${c.id}`)
    } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
  }

  return (
    <>
      <section className="hero">
        <h1>Which French public funding programmes fit your start-up?</h1>
        <p>
          GrantPilot checks your facts against rules quoted word for word from official sources (Service-Public,
          entreprises.gouv.fr, Bpifrance, the EIC…). An optional AI step reads your project description for the
          qualitative criteria, and <strong>you review every AI verdict before anything is confirmed.</strong>
        </p>
        <ol className="steps">
          <li><b>Facts</b> — company and founder details, checked automatically</li>
          <li><b>AI assessment</b> — optional, evidence quoted from your own description</li>
          <li><b>Your review</b> — approve or override each AI verdict</li>
          <li><b>Confirm</b> — results are frozen and logged</li>
        </ol>
      </section>
      <ErrorBox error={error} onClose={() => setError(null)} />
      <div className="grid2">
        <section className="card">
          <h2>Try the demo</h2>
          <p>Lumora Health Labs is a <strong>fictional</strong> Lyon start-up. Two facts are deliberately missing so you can
            see how the results change when you supply them.</p>
          <button className="primary" disabled={!!busy} onClick={() => open(api.createDemo(), 'demo')}>
            {busy === 'demo' ? <Spinner label="Creating…" /> : 'Open the fictional demo'}
          </button>
        </section>
        <section className="card">
          <h2>Start your own case</h2>
          <form onSubmit={e => { e.preventDefault(); open(api.createCase(name, description, {}), 'new') }}>
            <label>Company or project name
              <input value={name} onChange={e => setName(e.target.value)} required maxLength={200} />
            </label>
            <label>Project description <span className="hint">(used only if you run the AI step; you can edit it later)</span>
              <textarea rows={5} value={description} onChange={e => setDescription(e.target.value)} maxLength={8000}
                placeholder="What you build, how innovative it is, its stage, team, research links, market plans…" />
            </label>
            <p className="hint">{STATIC ? 'Your data stays in this browser: nothing is sent to a server.'
              : 'Your data is stored only in this GrantPilot server’s local database.'} You add company and founder
              facts on the next screen.</p>
            <button className="primary" disabled={!!busy || !name.trim()}>
              {busy === 'new' ? <Spinner label="Creating…" /> : 'Create case'}
            </button>
          </form>
        </section>
      </div>
      {cases.length > 0 && (
        <section className="card">
          <h2>Your cases in this browser</h2>
          <ul className="caselist">
            {cases.map(c => (
              <li key={c.id}>
                <a href={`#/case/${c.id}`}>{c.name}</a> <span className="hint">opened {fmtDate(c.savedAt)}</span>
                <button className="link" onClick={() => { savedCases.remove(c.id); setCases(savedCases.list()) }}>
                  forget
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
