import { useEffect, useState } from 'react'
import { api } from '../../api'
import { Badge, ErrorBox, Spinner } from '../../components/ui'
import { fmtDate } from '../../labels'
import type { Audit } from '../../types'

const ACTION: Record<string, string> = {
  case_created: 'Case created', profile_updated: 'Facts or description changed', ai_assessment_run: 'AI assessment run',
  assessment_approved: 'AI verdict approved', assessment_overridden: 'AI verdict overridden', assessment_reset: 'Decision undone',
  assessments_invalidated: 'AI verdicts discarded (description changed)', results_confirmed: 'Results confirmed',
  confirmation_invalidated: 'Confirmation re-opened',
}

function summarise(action: string, d: Record<string, unknown>): string {
  switch (action) {
    case 'profile_updated':
      return ((d.changes as { field: string; old?: unknown; new?: unknown }[]) ?? [])
        .map(c => c.field === 'description' || c.field === 'display_name' ? c.field : `${c.field}: ${c.old ?? '—'} → ${c.new ?? '—'}`).join('; ')
    case 'ai_assessment_run':
      return `${d.provider}: ${d.calls} API call(s), ${d.cache_hits ?? 0} cached, ${d.total_tokens} tokens, ${Object.keys((d.verdicts as object) ?? {}).length} verdict(s)`
    case 'assessment_approved':
    case 'assessment_overridden':
      return `${d.requirement_id} → ${d.status}${d.ai_status ? ` (AI: ${d.ai_status})` : ''}${d.note ? ` — “${d.note}”` : ''}`
    case 'assessment_reset': return String(d.requirement_id)
    case 'assessments_invalidated': return ((d.requirement_ids as string[]) ?? []).join(', ')
    case 'results_confirmed': return `snapshot ${String(d.snapshot_sha256).slice(0, 12)}`
    case 'confirmation_invalidated': return String(d.reason ?? '')
    case 'case_created': return `${((d.fields as string[]) ?? []).length} fact(s)${d.synthetic ? ', fictional demo' : ''}`
    default: return JSON.stringify(d)
  }
}

export default function AuditTab({ caseId, version }: { caseId: string; version: string }) {
  const [audit, setAudit] = useState<Audit | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { api.audit(caseId).then(setAudit).catch(e => setError((e as Error).message)) }, [caseId, version])
  if (error) return <ErrorBox error={error} />
  if (!audit) return <Spinner label="Loading audit trail…" />
  return (
    <section className="card">
      <h2>Audit trail</h2>
      <p>{audit.chain_valid
        ? <Badge tone="good">Integrity check passed</Badge>
        : <Badge tone="bad">Integrity check FAILED at event {audit.broken_at_seq}</Badge>}{' '}
        <span className="hint">Each event is chained to the previous one by a SHA-256 hash, so later edits are
          detectable. Your description text is never logged, only its hash.</span></p>
      <table className="audit">
        <thead><tr><th>#</th><th>When</th><th>Who</th><th>What</th><th>Details</th></tr></thead>
        <tbody>{audit.events.map(e => (
          <tr key={e.seq}><td>{e.seq}</td><td>{fmtDate(e.ts)}</td><td>{e.actor}</td><td>{ACTION[e.action] ?? e.action}</td>
            <td>{summarise(e.action, e.detail)}</td></tr>))}</tbody>
      </table>
    </section>
  )
}
