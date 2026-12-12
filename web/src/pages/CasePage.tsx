import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, savedCases } from '../api'
import { Badge, ErrorBox, Spinner } from '../components/ui'
import { fmtDate } from '../labels'
import type { AppConfig, CaseView, FieldSpec } from '../types'
import ResultsTab from './case/ResultsTab'
import ReviewTab from './case/ReviewTab'
import ProfileTab from './case/ProfileTab'
import AuditTab from './case/AuditTab'
import DeliverablesTab from './case/DeliverablesTab'

type Tab = 'results' | 'review' | 'profile' | 'deliverables' | 'audit'

export interface CaseCtx {
  c: CaseView
  config: AppConfig | null
  fields: FieldSpec[]
  run: (label: string, fn: () => Promise<CaseView>) => Promise<boolean>
  busy: string | null
  setTab: (t: Tab) => void
}

const TABS: Tab[] = ['results', 'review', 'profile', 'deliverables', 'audit']

export default function CasePage({ caseId, config, initialTab }: { caseId: string; config: AppConfig | null; initialTab?: string }) {
  const [c, setC] = useState<CaseView | null>(null)
  const [fields, setFields] = useState<FieldSpec[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [tab, setTabState] = useState<Tab>(TABS.includes(initialTab as Tab) ? initialTab as Tab : 'results')
  const setTab = useCallback((t: Tab) => {
    setTabState(t)
    window.history.replaceState(null, '', `#/case/${caseId}/${t}`)  // shareable, without re-mounting
  }, [caseId])

  const configRef = useRef(config)
  useEffect(() => { configRef.current = config }, [config])

  useEffect(() => {
    api.getCase(caseId).then(v => {
      setC(v)
      savedCases.add({ id: v.id, name: v.profile.display_name, savedAt: new Date().toISOString() })
    }).catch(e => {
      if (e instanceof ApiError && e.status === 404) {
        savedCases.remove(caseId)  // gone for good: do not keep offering it on the home page
        const cfg = configRef.current
        setError(cfg?.public_demo
          ? 'This case no longer exists. On this public demo, cases are deleted after '
            + `${cfg.retention_hours ?? 24} h of inactivity and whenever the free server restarts. `
            + 'Go back to the home page to open the demo again.'
          : 'This case no longer exists (it may have been deleted).')
      } else setError((e as Error).message)
    })
    api.fields().then(setFields).catch(() => undefined)
  }, [caseId])

  const run = useCallback(async (label: string, fn: () => Promise<CaseView>) => {
    setBusy(label); setError(null)
    try { setC(await fn()); return true } catch (e) { setError((e as Error).message); return false } finally { setBusy(null) }
  }, [])

  if (!c) return error ? <ErrorBox error={error} /> : <Spinner label="Loading case…" />
  const ctx: CaseCtx = { c, config, fields, run, busy, setTab }
  const pending = c.pending_review.length

  return (
    <>
      <div className="casehead">
        <div>
          <h1>{c.profile.display_name}</h1>
          <p className="hint">
            {c.profile.synthetic && <Badge tone="muted">Fictional demo data</Badge>} Assessed as of {c.as_of}
            {c.fixed_as_of && ' (fixed date for a reproducible demo)'} · last change {fmtDate(c.updated_at)}
          </p>
        </div>
        <Stepper c={c} />
      </div>
      <ErrorBox error={error} onClose={() => setError(null)} />
      <GateBanner ctx={ctx} />
      <nav className="tabs" role="tablist">
        {([['results', 'Results'], ['review', `Review${pending ? ` (${pending})` : ''}`], ['profile', 'Facts & description'], ['deliverables', c.state === 'confirmed' ? 'Deliverables' : 'Deliverables 🔒'], ['audit', 'Audit trail']] as [Tab, string][]).map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>{label}</button>
        ))}
      </nav>
      {tab === 'results' && <ResultsTab ctx={ctx} />}
      {tab === 'review' && <ReviewTab ctx={ctx} />}
      {tab === 'profile' && <ProfileTab ctx={ctx} />}
      {tab === 'deliverables' && <DeliverablesTab ctx={ctx} />}
      {tab === 'audit' && <AuditTab caseId={c.id} version={c.updated_at} />}
    </>
  )
}

function Stepper({ c }: { c: CaseView }) {
  const aiRan = Object.keys(c.assessments).length > 0
  const steps = [
    { label: 'Facts', done: Object.keys(c.profile.values).length > 0 },
    { label: 'AI assessment', done: aiRan, optional: true },
    { label: 'Your review', done: aiRan && c.pending_review.length === 0 },
    { label: 'Confirmed', done: c.state === 'confirmed' },
  ]
  return (
    <ol className="stepper" aria-label="Progress">
      {steps.map((s, i) => (
        <li key={s.label} className={s.done ? 'done' : ''}>
          <span className="n">{s.done ? '✓' : i + 1}</span>{s.label}{s.optional && <small> (optional)</small>}
        </li>
      ))}
    </ol>
  )
}

function GateBanner({ ctx }: { ctx: CaseCtx }) {
  const { c, run, busy, setTab } = ctx
  if (c.state === 'awaiting_review') {
    return (
      <div className="alert tone-review">
        <span><b>{c.pending_review.length} AI assessment(s) await your review.</b> Results that depend on them are
          marked “Awaiting your review”. Nothing can be confirmed until you approve or override each one.</span>
        <button className="primary" onClick={() => setTab('review')}>Review now</button>
      </div>
    )
  }
  if (c.state === 'ready_to_confirm') {
    return (
      <div className="alert tone-info">
        <span>Nothing awaits review. When the facts are right, confirm the results: they are frozen into a snapshot
          and recorded in the audit trail. Any later change re-opens the case.</span>
        <button className="primary" disabled={!!busy}
          onClick={() => run('confirm', async () => (await api.confirm(c.id)).case)}>
          {busy === 'confirm' ? <Spinner label="Confirming…" /> : 'Confirm results'}
        </button>
      </div>
    )
  }
  return (
    <div className="alert tone-good">
      <span><b>Confirmed {fmtDate(c.confirmed_at)}.</b> Snapshot <span className="mono">{c.confirmed_snapshot_sha256?.slice(0, 12)}</span>.
        {' '}<button className="link" onClick={() => setTab('deliverables')}>Open deliverables</button>
        {c.catalogue_changed_since_confirmation && ' The programme rules have changed since then: the results below use the current rules, the snapshot keeps the old ones. Confirm again after any change to update it.'}</span>
    </div>
  )
}
