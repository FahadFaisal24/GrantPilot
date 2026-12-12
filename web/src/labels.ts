import type { Outcome, ReqStatus } from './types'

export const OUTCOME: Record<Outcome, { label: string; tone: string; help: string }> = {
  PRELIMINARY_MATCH: { label: 'Preliminary match', tone: 'good', help: 'Every condition we could check is met. This is not a guarantee of eligibility or funding.' },
  AWAITING_REVIEW: { label: 'Awaiting your review', tone: 'review', help: 'Depends on AI assessments you have not reviewed yet.' },
  INFO_MISSING: { label: 'Information missing', tone: 'warn', help: 'Nothing blocks it so far, but some facts are missing.' },
  NEEDS_ASSESSMENT: { label: 'Needs assessment', tone: 'info', help: 'Factual checks pass; qualitative criteria still need assessing.' },
  NOT_ELIGIBLE: { label: 'Not eligible on the facts given', tone: 'bad', help: 'At least one mandatory condition is not met by the information provided.' },
  SOURCE_UNVERIFIED: { label: 'Source not verified', tone: 'muted', help: 'The official page could not be accessed, so GrantPilot makes no eligibility statement.' },
}
export const OUTCOME_ORDER: Outcome[] = ['PRELIMINARY_MATCH', 'AWAITING_REVIEW', 'INFO_MISSING', 'NEEDS_ASSESSMENT', 'NOT_ELIGIBLE', 'SOURCE_UNVERIFIED']

export const STATUS: Record<ReqStatus, { label: string; icon: string; tone: string }> = {
  MET: { label: 'Met', icon: '✓', tone: 'good' },
  NOT_MET: { label: 'Not met', icon: '✗', tone: 'bad' },
  MISSING_INFO: { label: 'Missing info', icon: '?', tone: 'warn' },
  NEEDS_EXPERT: { label: 'Expert check', icon: '⚑', tone: 'muted' },
  ASSESSMENT_PENDING: { label: 'To assess', icon: '…', tone: 'info' },
}

export const EVALUATION: Record<string, string> = {
  deterministic: 'Checked automatically from your facts',
  llm_assessed: 'Qualitative: assessed from your project description',
  expert_review: 'Needs a professional or the official rules',
}

export const ACTION_KIND: Record<string, string> = {
  blocker: 'Blocking', review_assessment: 'Review', provide_info: 'Provide', qualitative_check: 'Assess',
  expert_check: 'Check', next_step: 'Next step',
}

export const RULE_REVIEW: Record<string, { label: string; tone: string }> = {
  draft: { label: 'Draft', tone: 'muted' },
  curated: { label: 'AI-curated, not yet human-checked', tone: 'info' },
  validated: { label: 'Validated by a person', tone: 'good' },
  rejected: { label: 'Rejected', tone: 'bad' },
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: iso.length > 10 ? 'short' : undefined })
}
