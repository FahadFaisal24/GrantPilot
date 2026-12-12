import { useState } from 'react'
import { Badge, Quote } from '../../components/ui'
import { ACTION_KIND, EVALUATION, OUTCOME, OUTCOME_ORDER, RULE_REVIEW, STATUS } from '../../labels'
import type { ProgrammeAssessment } from '../../types'
import type { CaseCtx } from '../CasePage'

export default function ResultsTab({ ctx }: { ctx: CaseCtx }) {
  const sorted = [...ctx.c.results].sort((a, b) => OUTCOME_ORDER.indexOf(a.outcome) - OUTCOME_ORDER.indexOf(b.outcome))
  return (
    <>
      <div className="summary">
        {OUTCOME_ORDER.filter(o => ctx.c.outcome_counts[o]).map(o => (
          <span key={o} title={OUTCOME[o].help}><Badge tone={OUTCOME[o].tone}>{ctx.c.outcome_counts[o]} · {OUTCOME[o].label}</Badge></span>
        ))}
      </div>
      {sorted.map(a => <ProgrammeCard key={a.programme_id} a={a} ctx={ctx} />)}
    </>
  )
}

function ProgrammeCard({ a, ctx }: { a: ProgrammeAssessment; ctx: CaseCtx }) {
  const [open, setOpen] = useState(false)
  const o = OUTCOME[a.outcome]
  const groups = Object.fromEntries(a.groups.map(g => [g.group_id, g]))
  const seenGroups = new Set<string>()
  return (
    <article className={`card programme edge-${o.tone}`}>
      <header>
        <div>
          <h2>{a.programme_name}</h2>
          <p className="hint">
            {a.programme.funding_type && <>{a.programme.funding_type.replace('_', ' ')} · </>}
            {a.programme.benefit_en ?? a.programme.summary_en}
          </p>
        </div>
        <div className="outcome">
          <Badge tone={o.tone} title={o.help}>{o.label}</Badge>
          {a.provisional_outcome && <small>→ {OUTCOME[a.provisional_outcome].label} if you approve</small>}
        </div>
      </header>
      <p>{a.summary}</p>
      {a.actions.length > 0 && (
        <ul className="actions">
          {a.actions.map((x, i) => (
            <li key={i} className={`kind-${x.kind}`}>
              <Badge tone={x.kind === 'blocker' ? 'bad' : x.kind === 'review_assessment' ? 'review' : x.kind === 'provide_info' ? 'warn' : 'muted'}>
                {ACTION_KIND[x.kind] ?? x.kind}</Badge>{' '}
              {x.text.replace(/^(Provide|Blocking|Next step|To assess from your project description|Review AI assessment[^:]*|Confirm with an accountant\/adviser|Check in the official rules or with the programme team):\s*/, '')}
              {x.kind === 'provide_info' && x.field && <button className="link" onClick={() => ctx.setTab('profile')}>add it</button>}
              {x.kind === 'review_assessment' && <button className="link" onClick={() => ctx.setTab('review')}>review</button>}
            </li>
          ))}
        </ul>
      )}
      <button className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Hide' : 'Show'} the {a.requirements.length} rule(s) and official quotes
      </button>
      <span className="hint"> · rules: {a.human_validated_rules}/{a.total_rules} validated by a person
        ({RULE_REVIEW[a.catalogue_review_status]?.label ?? a.catalogue_review_status})</span>
      {open && (
        <div className="rules">
          {a.programme.known_limitations.length > 0 && (
            <div className="alert tone-warn"><div><b>Known limitations of our sources</b>
              <ul>{a.programme.known_limitations.map((l, i) => <li key={i}>{l}</li>)}</ul></div></div>
          )}
          {a.requirements.length === 0 && <p className="hint">No rules asserted: the official source could not be accessed.</p>}
          {a.requirements.map(r => {
            const s = STATUS[r.status]
            const g = r.group_id ? groups[r.group_id] : undefined
            const firstOfGroup = g && !seenGroups.has(g.group_id)
            if (g) seenGroups.add(g.group_id)
            const src = a.programme.sources.find(x => x.source_id === r.source_id)
            return (
              <div key={r.requirement_id}>
                {firstOfGroup && g && (
                  <div className="group"><Badge tone={STATUS[g.status].tone}>{STATUS[g.status].icon} {STATUS[g.status].label}</Badge>{' '}
                    <b>Any one of these:</b> {g.label}</div>
                )}
                <div className={`rule ${g ? 'in-group' : ''}`}>
                  <div className="rulehead">
                    <Badge tone={s.tone}>{s.icon} {s.label}</Badge>
                    {r.provisional && <Badge tone="review">AI, provisional</Badge>}
                    {r.qualitative?.review_state === 'approved' && <Badge tone="good">approved by you</Badge>}
                    {r.qualitative?.review_state === 'overridden' && <Badge tone="good">your decision</Badge>}
                    <b>{r.description_en}</b>
                  </div>
                  <p className="hint">{EVALUATION[r.evaluation]} · {r.explanation}</p>
                  <Quote text={r.quote_fr} source={src} />
                </div>
              </div>
            )
          })}
        </div>
      )}
    </article>
  )
}
