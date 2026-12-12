import { useMemo, useState } from 'react'
import { api, savedCases } from '../../api'
import { Badge, Spinner } from '../../components/ui'
import { go } from '../../nav'
import type { FieldSpec } from '../../types'
import type { CaseCtx } from '../CasePage'

const PROVENANCE: Record<string, string> = {
  founder_declared: 'you declared', founder_corrected: 'you corrected', derived: 'calculated', document_extracted: 'from a document',
}

function toInput(v: unknown): string {
  if (v === undefined || v === null) return ''
  if (typeof v === 'boolean') return v ? 'true' : 'false'
  return String(v)
}

export default function ProfileTab({ ctx }: { ctx: CaseCtx }) {
  const { c, fields, busy, run } = ctx
  const values = c.profile.values
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [desc, setDesc] = useState(c.profile.description)
  const needed = useMemo(() => new Set(c.results.flatMap(a => a.actions.filter(x => x.kind === 'provide_info' && x.field).map(x => x.field!))), [c])
  const derived = new Set(Object.entries(values).filter(([, v]) => v.provenance === 'derived').map(([k]) => k))
  const editable = fields.filter(f => !['days_since_activity_start', 'company_age_years'].includes(f.name) || !values['company_registration_date'])
  const groups: [string, FieldSpec[]][] = [
    ['Company', editable.filter(f => !f.name.startsWith('founder_'))],
    ['Founder', editable.filter(f => f.name.startsWith('founder_'))],
  ]
  const changed = Object.entries(draft).filter(([k, v]) => v !== toInput(values[k]?.value))

  function save() {
    const payload: Record<string, unknown> = {}
    for (const [k, v] of changed) {
      const spec = fields.find(f => f.name === k)!
      payload[k] = v === '' ? null : spec.type === 'number' ? Number(v) : spec.type === 'bool' ? v === 'true' : v
    }
    run('facts', () => api.updateProfile(c.id, { values: payload })).then(ok => ok && setDraft({}))
  }

  return (
    <>
      <section className="card">
        <h2>Project description</h2>
        <p className="hint">Used only by the optional AI step. Changing it discards AI verdicts and your decisions on
          them, because they were based on the old text.</p>
        <textarea rows={7} value={desc} onChange={e => setDesc(e.target.value)} maxLength={8000} />
        <div className="buttons">
          <button className="primary" disabled={!!busy || desc.trim() === c.profile.description}
            onClick={() => run('desc', () => api.updateProfile(c.id, { description: desc }))}>
            {busy === 'desc' ? <Spinner label="Saving…" /> : 'Save description'}
          </button>
          <span className="hint">{desc.length}/8000</span>
        </div>
      </section>

      <section className="card">
        <div className="rowhead">
          <h2>Facts</h2>
          <button className="primary" disabled={!!busy || changed.length === 0} onClick={save}>
            {busy === 'facts' ? <Spinner label="Saving…" /> : `Save ${changed.length || ''} change(s)`}
          </button>
        </div>
        <p className="hint">Leave a field empty if you do not know: GrantPilot never treats unknown facts as met.
          Fields marked <Badge tone="warn">needed</Badge> are asked for by at least one programme.</p>
        {groups.map(([title, list]) => (
          <fieldset key={title}>
            <legend>{title}</legend>
            <div className="fields">
              {list.map(f => {
                const cur = values[f.name]
                const val = draft[f.name] ?? toInput(cur?.value)
                const set = (v: string) => setDraft(d => ({ ...d, [f.name]: v }))
                const id = `f-${f.name}`
                return (
                  <div key={f.name} className={`field ${needed.has(f.name) && !cur ? 'needed' : ''}`}>
                    <label htmlFor={id}>{f.description}
                      {f.max === 1 && f.type === 'number' && <span className="hint"> (fraction: 0.22 = 22%)</span>}</label>
                    {f.type === 'bool' ? (
                      <select id={id} value={val} onChange={e => set(e.target.value)} disabled={derived.has(f.name)}>
                        <option value="">Unknown</option><option value="true">Yes</option><option value="false">No</option>
                      </select>
                    ) : (
                      <input id={id} type={f.type === 'number' ? 'number' : f.type === 'date' ? 'date' : 'text'} value={val}
                        step="any" min={f.min ?? undefined} max={f.max ?? undefined} disabled={derived.has(f.name)}
                        onChange={e => set(e.target.value)} />
                    )}
                    <span className="hint">
                      {needed.has(f.name) && !cur && <Badge tone="warn">needed</Badge>}
                      {cur && PROVENANCE[cur.provenance]}{cur?.evidence && ` — ${cur.evidence}`}
                    </span>
                  </div>
                )
              })}
            </div>
          </fieldset>
        ))}
      </section>

      <section className="card danger">
        <h2>Delete this case</h2>
        <p className="hint">Permanently removes the case, its AI verdicts, your decisions and its audit trail from this
          server. This cannot be undone.</p>
        <button className="danger" disabled={!!busy} onClick={async () => {
          if (!window.confirm(`Permanently delete “${c.profile.display_name}” and its audit trail? This cannot be undone.`)) return
          await api.deleteCase(c.id); savedCases.remove(c.id); go('/')
        }}>Delete permanently</button>
      </section>
    </>
  )
}
