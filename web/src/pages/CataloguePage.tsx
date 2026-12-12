import { useEffect, useState } from 'react'
import { api } from '../api'
import { Badge, ErrorBox, Quote, Spinner } from '../components/ui'
import { EVALUATION, RULE_REVIEW } from '../labels'
import type { AppConfig, CatalogueEntry, Condition, Programme, Requirement } from '../types'

const OP: Record<string, string> = { lt: '<', lte: '≤', gt: '>', gte: '≥', eq: '=', neq: '≠', in: 'in', not_in: 'not in', is_true: 'is yes', is_false: 'is no' }

function cond(c: Condition) {
  const v = c.value_number ?? c.value_date ?? c.value_text ?? ''
  return `${c.field} ${OP[c.operator] ?? c.operator} ${v}`.trim()
}

export default function CataloguePage({ config, initial }: { config: AppConfig | null; initial?: string }) {
  const [list, setList] = useState<CatalogueEntry[]>([])
  const [sel, setSel] = useState<Programme | null>(null)
  const [error, setError] = useState<string | null>(null)
  const canReview = !!config?.catalogue_review_enabled
  const load = () => api.catalogue().then(setList).catch(e => setError((e as Error).message))
  useEffect(() => { load(); if (initial) api.programme(initial).then(setSel).catch(() => undefined) }, [initial])

  return (
    <>
      <h1>Programme rules</h1>
      <p>
        Each rule was extracted with AI from an official page, then curated; every quote is checked word for word
        against our stored copy of the source. <b>“AI-curated”</b> rules have not yet been checked by a person.
        {canReview ? ' Mark each rule as validated or rejected after comparing it with the quote and the official page.'
          : ' Rule review is turned off on this server (read-only).'}
      </p>
      <ErrorBox error={error} onClose={() => setError(null)} />
      <div className="catalogue">
        <ul className="proglist">
          {list.map(p => (
            <li key={p.id}>
              <button className={sel?.id === p.id ? 'active' : ''} onClick={() => { window.history.replaceState(null, '', `#/catalogue/${p.id}`); api.programme(p.id).then(setSel).catch(e => setError(e.message)) }}>
                <b>{p.name}</b>
                <span className="hint">{p.verification_state === 'source_unverified' ? 'source not accessible' : `${p.validated_requirements}/${p.requirements} validated`}</span>
              </button>
            </li>
          ))}
        </ul>
        <div>{sel ? <ProgrammeRules p={sel} canReview={canReview} onChange={p => { setSel(p); load() }} onError={setError} />
          : <p className="hint">Choose a programme.</p>}</div>
      </div>
    </>
  )
}

function ProgrammeRules({ p, canReview, onChange, onError }: {
  p: Programme; canReview: boolean; onChange: (p: Programme) => void; onError: (e: string) => void
}) {
  return (
    <section className="card">
      <h2>{p.name}</h2>
      {p.scheme_scope && <p><b>Scope:</b> {p.scheme_scope}</p>}
      <ul className="hint">{p.sources.map(s => (
        <li key={s.source_id}><a href={s.url} target="_blank" rel="noreferrer">{s.authority}</a>{' '}
          {s.available ? `· captured ${s.retrieved_at?.slice(0, 10)} (${s.capture})` : <Badge tone="bad">not accessible</Badge>}
          {s.access_note && ` — ${s.access_note}`}</li>))}</ul>
      {p.known_limitations.length > 0 && <div className="alert tone-warn"><div><b>Known limitations</b>
        <ul>{p.known_limitations.map((l, i) => <li key={i}>{l}</li>)}</ul></div></div>}
      {p.requirements.length === 0 && <p className="hint">No rules: GrantPilot asserts nothing without an accessible official source.</p>}
      {p.requirements.map(r => <Rule key={r.id} r={r} p={p} canReview={canReview} onChange={onChange} onError={onError} />)}
    </section>
  )
}

function Rule({ r, p, canReview, onChange, onError }: {
  r: Requirement; p: Programme; canReview: boolean; onChange: (p: Programme) => void; onError: (e: string) => void
}) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const rs = RULE_REVIEW[r.review_status]
  const src = p.sources.find(s => s.source_id === r.source_id)
  async function set(status: string) {
    setBusy(true)
    try { onChange((await api.reviewRule(r.id, status, note || undefined)).programme); setNote('') }
    catch (e) { onError((e as Error).message) } finally { setBusy(false) }
  }
  const logic = r.conditions.length ? r.conditions.map(cond).join('  AND  ')
    : r.depends_on_programme ? `same result as ${r.depends_on_programme}` : null
  return (
    <div className="rule">
      <div className="rulehead">
        <Badge tone={rs.tone}>{rs.label}</Badge>
        {r.group_logic === 'any' && <Badge tone="info">any one of: {r.group_label}</Badge>}
        <b>{r.description_en}</b>
      </div>
      <p className="hint">{EVALUATION[r.evaluation]}{logic && <> · <code>{logic}</code></>}</p>
      <Quote text={r.quote_fr} source={src} />
      {r.curation_rationale && <p className="hint">Why this rule: {r.curation_rationale}</p>}
      {r.reviewer_note && <p className="hint">Reviewer note: {r.reviewer_note}</p>}
      {canReview && (
        <div className="buttons">
          <input placeholder="Note (required to reject)" value={note} onChange={e => setNote(e.target.value)} maxLength={1000} />
          <button className="good" disabled={busy || r.review_status === 'validated'} onClick={() => set('validated')}>✓ Validate</button>
          <button className="danger" disabled={busy || !note.trim() || r.review_status === 'rejected'} onClick={() => set('rejected')}>✗ Reject</button>
          {r.review_status !== 'curated' && <button disabled={busy} onClick={() => set('curated')}>Undo</button>}
          {busy && <Spinner label="Saving…" />}
        </div>
      )}
    </div>
  )
}
