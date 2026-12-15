import { useState } from 'react'
import { api } from '../../api'
import { Badge, Highlighted, Quote, Spinner } from '../../components/ui'
import { STATUS, fmtDate } from '../../labels'
import type { AssessorRun, ProgrammeAssessment, Qualitative, RequirementResult } from '../../types'
import type { CaseCtx } from '../CasePage'

const OVERRIDE_OPTIONS: [string, string][] = [
  ['MET', 'It is true for us (met)'],
  ['NOT_MET', 'It is not true for us (not met)'],
  ['MISSING_INFO', 'Not enough information yet'],
  ['NEEDS_EXPERT', 'Unsure: needs an expert'],
]

function findReq(results: ProgrammeAssessment[], rid: string): [ProgrammeAssessment, RequirementResult] | null {
  for (const a of results) {
    const r = a.requirements.find(x => x.requirement_id === rid)
    if (r) return [a, r]
  }
  return null
}

export default function ReviewTab({ ctx }: { ctx: CaseCtx }) {
  const { c } = ctx
  const decided = Object.entries(c.assessments).filter(([, q]) => q.review_state !== 'provisional')
  return (
    <>
      <AiRunner ctx={ctx} />
      <section>
        <h2>Awaiting your review ({c.pending_review.length})</h2>
        {c.pending_review.length === 0 && <p className="hint">Nothing to review. {Object.keys(c.assessments).length === 0 && 'Run the AI assessment above, or skip it: qualitative criteria then stay “to assess”.'}</p>}
        {c.pending_review.map(rid => <ReviewItem key={rid} rid={rid} ctx={ctx} />)}
      </section>
      {decided.length > 0 && (
        <section>
          <h2>Your decisions ({decided.length})</h2>
          <ul className="decisions">
            {decided.map(([rid, q]) => {
              const found = findReq(c.results, rid)
              return (
                <li key={rid}>
                  <Badge tone={STATUS[q.status].tone}>{STATUS[q.status].icon} {STATUS[q.status].label}</Badge>{' '}
                  <b>{found?.[1].description_en ?? rid}</b>{' '}
                  <span className="hint">
                    {q.review_state === 'approved' ? 'AI verdict approved' : `your decision${q.ai_status ? ` (AI said ${STATUS[q.ai_status as keyof typeof STATUS]?.label ?? q.ai_status})` : ''}`}
                    {q.reviewer_note && ` — “${q.reviewer_note}”`} · {fmtDate(q.reviewed_at)}
                  </span>{' '}
                  <button className="link" disabled={!!ctx.busy} onClick={() => ctx.run('reset', () => api.reset(c.id, rid))}>undo</button>
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </>
  )
}

function AiRunner({ ctx }: { ctx: CaseCtx }) {
  const { c, config, busy } = ctx
  const [last, setLast] = useState<AssessorRun | null>(null)
  const llm = config?.llm
  const noDesc = !c.profile.description.trim()
  return (
    <section className="card">
      <h2>AI assessment of qualitative criteria <small className="hint">(optional)</small></h2>
      <p>
        Some criteria are qualitative (“is the product new?”). The AI reads <b>only your project description</b> and
        the official criterion text, and must quote your description word for word as evidence. Quotes that cannot be
        found are discarded automatically. Every verdict is provisional until you review it.
      </p>
      {llm?.mode === 'replay' ? (
        <p className="hint">Static version: nothing leaves your browser. For the fictional demo, the AI answers recorded
          with {llm.primary_model} (Groq Free plan) are replayed; for any other description no AI verdict is available
          here, and the criteria stay “to assess”.</p>
      ) : llm?.configured ? (
        <p className="hint">Provider: <b>{llm.provider}</b> ({llm.plan ?? ''} plan) · model {llm.primary_model}
          {llm.fallback_model && ` (fallback ${llm.fallback_model})`}. Your description is sent to this provider
          {llm.provider === 'groq' && ' (processed in the United States; not used for training under its terms)'}. Your
          other facts (revenue, age…) are not sent.</p>
      ) : (
        <p className="hint">The AI provider is turned off on this server. Deterministic checks still work; qualitative
          criteria stay “to assess”, and you can decide them yourself in the review list once they appear.</p>
      )}
      <button className="primary" disabled={!!busy || !llm?.configured || noDesc}
        onClick={async () => {
          let run: AssessorRun | null = null
          const ok = await ctx.run('ai', async () => { const r = await api.runAi(c.id); run = r.run; return r.case })
          if (ok) setLast(run)
        }}>
        {busy === 'ai' ? <Spinner label="Assessing… (can take up to a minute on the free tier)" /> : noDesc ? 'Add a project description first' : llm?.mode === 'replay' ? 'Assess (recorded answers)' : 'Send description and assess'}
      </button>
      {last && (
        <div className="runreport">
          <p><b>{last.calls}</b> API call(s), <b>{last.cache_hits}</b> answered from cache, <b>{last.total_tokens}</b> tokens used.</p>
          <ul>{last.programmes.map(p => (
            <li key={p.programme_id}><Badge tone={p.status === 'assessed' ? 'good' : p.status === 'error' ? 'bad' : 'muted'}>{p.status}</Badge>{' '}
              {p.programme_id}{p.model && <span className="hint"> · {p.model}{p.cached ? ' (cached)' : ''}</span>}
              {p.reason && <span className="hint"> — {p.reason}</span>}</li>))}</ul>
        </div>
      )}
    </section>
  )
}

function ReviewItem({ rid, ctx }: { rid: string; ctx: CaseCtx }) {
  const { c, busy, run } = ctx
  const q: Qualitative = c.assessments[rid]
  const found = findReq(c.results, rid)
  const [mode, setMode] = useState<'view' | 'override'>('view')
  const [status, setStatus] = useState('MET')
  const [note, setNote] = useState('')
  const [showDesc, setShowDesc] = useState(false)
  if (!found || !q) return null
  const [a, r] = found
  const s = STATUS[q.status]
  const src = a.programme.sources.find(x => x.source_id === r.source_id)
  return (
    <article className="card review">
      <p className="hint">{a.programme_name}</p>
      <h3>{r.description_en}</h3>
      <Quote text={r.quote_fr} source={src} />
      <div className="verdict">
        <span>AI verdict:</span> <Badge tone={s.tone}>{s.icon} {s.label}</Badge>
        <span className="hint">{q.model}</span>
      </div>
      <p>{q.explanation}</p>
      {q.evidence.length > 0 && (
        <div><b>Evidence found in your description</b> (verified word for word):
          <ul className="evidence">{q.evidence.map((e, i) => <li key={i}>“{e}”</li>)}</ul></div>
      )}
      {q.unverified_quotes.length > 0 && (
        <div className="alert tone-warn"><div><b>Discarded:</b> the AI also gave quotes that are not in your description
          (or are too short to count), so they were not used:
          <ul>{q.unverified_quotes.map((e, i) => <li key={i}>“{e}”</li>)}</ul></div></div>
      )}
      <button className="link" onClick={() => setShowDesc(!showDesc)}>{showDesc ? 'Hide' : 'Show'} your description with the evidence highlighted</button>
      {showDesc && <Highlighted text={c.profile.description} quotes={q.evidence} />}
      <p className="hint">Check: does the evidence really show what the criterion asks? The AI can be wrong.</p>
      {mode === 'view' ? (
        <div className="buttons">
          <button className="primary" disabled={!!busy} onClick={() => run(`approve-${rid}`, () => api.approve(c.id, rid))}>
            {busy === `approve-${rid}` ? <Spinner label="Saving…" /> : q.status === 'MISSING_INFO' ? 'Agree: not shown in my description' : 'Approve this verdict'}
          </button>
          <button onClick={() => setMode('override')}>Decide differently</button>
        </div>
      ) : (
        <form className="override" onSubmit={async e => { e.preventDefault(); if (await run(`override-${rid}`, () => api.override(c.id, rid, status, note))) setMode('view') }}>
          <label>Your decision
            <select value={status} onChange={e => setStatus(e.target.value)}>
              {OVERRIDE_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <label>Reason (kept in the audit trail)
            <input value={note} onChange={e => setNote(e.target.value)} required maxLength={1000}
              placeholder="e.g. Our research is done with a CNRS lab" />
          </label>
          <div className="buttons">
            <button className="primary" disabled={!!busy || !note.trim()}>Save my decision</button>
            <button type="button" onClick={() => setMode('view')}>Cancel</button>
          </div>
        </form>
      )}
    </article>
  )
}
