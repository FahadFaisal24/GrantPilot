import { useEffect, useState, type ReactNode } from 'react'
import { api, STATIC } from '../../api'
import { Badge, ErrorBox, Spinner } from '../../components/ui'
import { OUTCOME, fmtDate } from '../../labels'
import type { Deliverables, Draft } from '../../types'
import type { CaseCtx } from '../CasePage'

const CHECK_LABEL: Record<string, string> = {
  unsupported_number: 'Number not found in your facts or description',
  unknown_fact_key: 'Refers to a fact you did not provide',
  risky_wording: 'Claim to double-check',
}

export default function DeliverablesTab({ ctx }: { ctx: CaseCtx }) {
  const { c } = ctx
  const [d, setD] = useState<Deliverables | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [personal, setPersonal] = useState(false)
  const reload = () => api.deliverables(c.id).then(setD).catch(e => setError((e as Error).message))
  useEffect(() => {
    if (c.state === 'confirmed') api.deliverables(c.id).then(setD).catch(e => setError((e as Error).message))
  }, [c.id, c.state, c.updated_at])

  if (c.state !== 'confirmed') {
    return (
      <section className="card">
        <h2>Deliverables are available after you confirm</h2>
        <p>The ranking, meeting brief, calendar, AI draft and dossier are built only from results you have
          confirmed, so nothing is exported that you have not checked.</p>
        {c.state === 'awaiting_review'
          ? <button className="primary" onClick={() => ctx.setTab('review')}>Review the AI verdicts first</button>
          : <p className="hint">Use “Confirm results” above when the facts are right.</p>}
      </section>
    )
  }
  if (!d) return error ? <ErrorBox error={error} /> : <Spinner label="Preparing deliverables…" />
  const b = d.brief

  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(label); setError(null)
    try { await fn(); await reload() } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
  }

  return (
    <>
      <ErrorBox error={error} onClose={() => setError(null)} />
      <section className="card">
        <div className="rowhead">
          <h2>Export</h2>
          <span className="hint">From the snapshot confirmed on {fmtDate(c.confirmed_at)}</span>
        </div>
        <div className="buttons">
          <ExportLink caseId={c.id} fmt="html" open personal={personal} className="btn primary" onError={setError}>
            Open printable dossier (save as PDF)</ExportLink>
          <ExportLink caseId={c.id} fmt="html" personal={personal} className="btn" onError={setError}>Download HTML</ExportLink>
          <ExportLink caseId={c.id} fmt="md" personal={personal} className="btn" onError={setError}>Download Markdown</ExportLink>
          <ExportLink caseId={c.id} fmt="ics" personal={false} disabled={!b.key_dates.length}
            className={`btn ${b.key_dates.length ? '' : 'disabled'}`} onError={setError}>Add key dates to calendar (.ics)</ExportLink>
        </div>
        <label className="check"><input type="checkbox" checked={personal} onChange={e => setPersonal(e.target.checked)} />
          Include my personal situation (age, unemployment benefits, ACRE history…). Leave this off if you will share the dossier.</label>
        <p className="hint">The dossier contains the ranking, key dates, meeting brief, every rule with its official
          quote and source, your AI-review decisions, approved drafts only, and AI usage. Each export is logged.</p>
      </section>

      <section className="card">
        <h2>Ranking</h2>
        <p className="hint">{b.ranking_note}</p>
        <ol className="ranking">
          {b.ranking.map(r => (
            <li key={r.programme_id} className={r.recommended ? '' : 'dim'}>
              <div className="rulehead"><b>{r.programme_name}</b> <Badge tone={OUTCOME[r.outcome].tone}>{r.tier_label}</Badge></div>
              <ul className="hint">{r.reasons.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </li>
          ))}
        </ol>
      </section>

      <section className="card">
        <h2>Key dates</h2>
        {b.key_dates.length === 0
          ? <p className="hint">No dated item was found in the official sources for the programmes still in play, and no
            rule-based deadline is ahead of you. GrantPilot does not invent dates: check each official page for calls.</p>
          : <ul className="dates">{b.key_dates.map((k, i) => (
            <li key={i}><b>{k.date}</b> — {k.label}<br />
              <span className="hint">{k.basis} « {k.quote_fr} »{k.source_url && <> · <a href={k.source_url} target="_blank" rel="noreferrer">source</a></>}</span></li>))}</ul>}
      </section>

      <section className="card">
        <h2>Meeting brief</h2>
        <p className="hint">For an appointment with a Bpifrance, Initiative France or other adviser. Built without AI from your confirmed results.</p>
        <h3>Programmes to discuss</h3>
        {b.discuss.map(p => (
          <div key={p.programme_id} className="briefprog">
            <b>{p.name}</b> <span className="hint">— {p.status}</span>
            {p.to_do.length > 0 && <><p className="sub">Before the meeting</p><ul>{p.to_do.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
            {p.questions.length > 0 && <><p className="sub">Questions to ask</p><ul>{p.questions.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
            {p.next_steps.length > 0 && <><p className="sub">Next steps</p><ul>{p.next_steps.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
          </div>
        ))}
        {b.not_pursued.length > 0 && (
          <><h3>Not pursued for now</h3>
            <ul>{b.not_pursued.map(p => <li key={p.programme_id}><b>{p.name}</b> — {p.why.join('; ')}<br /><span className="hint">{p.questions.join(' ')}</span></li>)}</ul></>
        )}
      </section>

      <section className="card">
        <h2>Project presentation draft (French) <small className="hint">(optional, AI)</small></h2>
        <p>The AI writes a short presentation from your description and company facts only (not your personal
          situation). GrantPilot then checks it: numbers that are not in your facts, unknown facts and risky claims are
          flagged. It stays out of the dossier until you approve it.</p>
        <button className="primary" disabled={!!busy || !d.llm.configured || d.llm.mode === 'replay' || !c.profile.description.trim()}
          onClick={() => act('new', () => api.newDraft(c.id))}>
          {busy === 'new' ? <Spinner label="Drafting… (up to a minute)" /> : d.llm.mode === 'replay' ? 'AI drafting needs the server version (run locally)'
            : !d.llm.configured ? 'AI is turned off on this server' : 'Draft with AI'}
        </button>
        {d.drafts.map(dr => <DraftCard key={dr.id} dr={dr} caseId={c.id} busy={busy} act={act} />)}
      </section>
    </>
  )
}

function DraftCard({ dr, caseId, busy, act }: {
  dr: Draft; caseId: string; busy: string | null; act: (l: string, fn: () => Promise<unknown>) => Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(dr.title)
  const [text, setText] = useState(dr.paragraphs.join('\n\n'))
  const tone = dr.stale ? 'muted' : dr.status === 'approved' ? 'good' : 'review'
  const label = dr.stale ? 'From an earlier confirmation (not exported)' : dr.status === 'approved' ? 'Approved by you' : 'Provisional: not exported until approved'
  return (
    <article className={`draftcard edge-${tone}`}>
      <div className="rulehead"><Badge tone={tone}>{label}</Badge>
        <span className="hint">{dr.model} · {dr.cached ? 'from cache' : `${dr.prompt_tokens + dr.completion_tokens} tokens`} · {fmtDate(dr.created_at)}{dr.edited && ' · edited by you'}</span></div>
      {editing ? (
        <form onSubmit={async e => { e.preventDefault(); await act(`edit-${dr.id}`, () => api.editDraft(caseId, dr.id, title, text.split(/\n\s*\n/))); setEditing(false) }}>
          <label>Title<input value={title} onChange={e => setTitle(e.target.value)} required maxLength={300} /></label>
          <label>Text (blank line between paragraphs)<textarea rows={12} value={text} onChange={e => setText(e.target.value)} lang="fr" /></label>
          <div className="buttons"><button className="primary" disabled={!!busy}>Save edits</button>
            <button type="button" onClick={() => setEditing(false)}>Cancel</button></div>
        </form>
      ) : (
        <div lang="fr"><h3>{dr.title}</h3>{dr.paragraphs.map((p, i) => (
          <p key={i} className={dr.checks.some(x => x.paragraph === i) ? 'flagged' : ''}>{p}</p>))}</div>
      )}
      {dr.checks.length > 0 && (
        <div className="alert tone-warn"><div><b>Please check before approving</b>
          <ul>{dr.checks.map((x, i) => <li key={i}>Paragraph {x.paragraph + 1}: {CHECK_LABEL[x.kind] ?? x.kind} — {x.detail}</li>)}</ul></div></div>
      )}
      {dr.missing_information.length > 0 && (
        <p className="hint">A reviewer would also expect: {dr.missing_information.join('; ')}.</p>
      )}
      {!dr.stale && !editing && (
        <div className="buttons">
          {dr.status !== 'approved' && <button className="primary" disabled={!!busy}
            onClick={() => act(`approve-${dr.id}`, () => api.approveDraft(caseId, dr.id))}>Approve for export</button>}
          <button disabled={!!busy} onClick={() => { setTitle(dr.title); setText(dr.paragraphs.join('\n\n')); setEditing(true) }}>Edit</button>
          <button className="danger" disabled={!!busy} onClick={() => window.confirm('Delete this draft?') && act(`del-${dr.id}`, () => api.deleteDraft(caseId, dr.id))}>Delete</button>
        </div>
      )}
    </article>
  )
}

/** Server build: a plain link to the export endpoint. Static build: the file is generated in the browser. */
function ExportLink({ caseId, fmt, personal, open = false, disabled = false, className, onError, children }: {
  caseId: string; fmt: 'md' | 'html' | 'ics'; personal: boolean; open?: boolean; disabled?: boolean
  className: string; onError: (msg: string) => void; children: ReactNode
}) {
  if (!STATIC) {
    return (
      <a className={className} aria-disabled={disabled} href={disabled ? undefined : api.exportUrl(caseId, fmt, !open, personal)}
        {...(open ? { target: '_blank', rel: 'noreferrer' } : {})}>{children}</a>
    )
  }
  async function generate() {
    // Open the tab synchronously (inside the click) so pop-up blockers allow it, then fill it.
    const tab = open ? window.open('', '_blank') : null
    try {
      const f = await api.exportFile(caseId, fmt, personal)
      const url = URL.createObjectURL(new Blob([f.content], { type: `${f.media_type};charset=utf-8` }))
      if (tab) tab.location.href = url
      else {
        const a = document.createElement('a')
        a.href = url
        a.download = f.filename
        a.click()
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) {
      tab?.close()
      onError((e as Error).message)
    }
  }
  return <button type="button" className={className} disabled={disabled} onClick={generate}>{children}</button>
}
