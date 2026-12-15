export type ReqStatus = 'MET' | 'NOT_MET' | 'MISSING_INFO' | 'NEEDS_EXPERT' | 'ASSESSMENT_PENDING'
export type Outcome =
  | 'SOURCE_UNVERIFIED' | 'NOT_ELIGIBLE' | 'INFO_MISSING' | 'NEEDS_ASSESSMENT'
  | 'PRELIMINARY_MATCH' | 'AWAITING_REVIEW'
export type CaseState = 'awaiting_review' | 'ready_to_confirm' | 'confirmed'

export interface ProfileValue { value: unknown; provenance: string; evidence?: string | null }
export interface Profile {
  profile_id: string; display_name: string; description: string; synthetic: boolean
  values: Record<string, ProfileValue>
}

export interface Qualitative {
  requirement_id: string | null; status: Exclude<ReqStatus, 'ASSESSMENT_PENDING'>; explanation: string
  evidence: string[]; unverified_quotes: string[]; assessed_by: 'llm' | 'founder'
  model: string | null; provider: string | null; review_state: 'provisional' | 'approved' | 'overridden'
  ai_status: string | null; reviewer_note: string | null; reviewed_at: string | null
}

export interface ConditionResult {
  field: string; operator: string; expected: string; actual: string | null
  actual_provenance: string | null; status: 'MET' | 'NOT_MET' | 'MISSING_INFO'
}
export interface RequirementResult {
  requirement_id: string; description_en: string; category: string; evaluation: string
  status: ReqStatus; explanation: string; conditions: ConditionResult[]
  group_id: string | null; group_label: string | null; quote_fr: string; source_id: string
  review_status: string; qualitative: Qualitative | null; provisional: boolean
}
export interface GroupResult { group_id: string; label: string; status: ReqStatus; member_ids: string[]; satisfied_by: string[] }
export interface ActionItem { kind: string; requirement_id: string; text: string; field: string | null }
export interface SourceRef {
  source_id: string; url: string; authority: string; retrieved_at: string | null
  text_sha256: string | null; capture: string | null; available: boolean; access_note: string | null
}
export interface ProgrammeMeta {
  funding_type: string | null; benefit_en: string | null; summary_en: string | null
  availability: string; verification_state: string; known_limitations: string[]; sources: SourceRef[]
}
export interface ProgrammeAssessment {
  programme_id: string; programme_name: string; outcome: Outcome; provisional_outcome: Outcome | null
  summary: string; requirements: RequirementResult[]; groups: GroupResult[]; actions: ActionItem[]
  counts: Record<string, number>; catalogue_review_status: string
  human_validated_rules: number; total_rules: number; programme: ProgrammeMeta
}
export interface CaseView {
  id: string; created_at: string; updated_at: string; state: CaseState; as_of: string; fixed_as_of: string | null
  profile: Profile; pending_review: string[]; assessments: Record<string, Qualitative>
  outcome_counts: Record<string, number>; confirmed_at: string | null; confirmed_snapshot_sha256: string | null
  catalogue_changed_since_confirmation: boolean; results: ProgrammeAssessment[]
}
export interface FieldSpec { name: string; type: 'number' | 'date' | 'bool' | 'text'; min: number | null; max: number | null; description: string }
export interface ProgrammeRun {
  programme_id: string; status: string; reason: string | null; requirement_ids: string[]
  model: string | null; cached: boolean
}
export interface AssessorRun { provider: string; programmes: ProgrammeRun[]; calls: number; cache_hits: number; total_tokens: number }
export interface AuditEvent { seq: number; ts: string; actor: string; action: string; detail: Record<string, unknown>; hash: string }
export interface Audit { chain_valid: boolean; broken_at_seq: number | null; events: AuditEvent[] }
export interface LlmStatus { provider: string; configured: boolean; primary_model?: string | null; fallback_model?: string | null; plan?: string; mode?: string }
export interface AppConfig { catalogue_review_enabled: boolean; llm: LlmStatus; public_demo?: boolean; retention_hours?: number | null; static_site?: boolean }

export interface Condition { field: string; operator: string; value_number: number | null; value_text: string | null; value_date: string | null }
export interface Requirement {
  id: string; description_en: string; category: string; evaluation: string; conditions: Condition[]
  group_id: string | null; group_logic: string; group_label: string | null; depends_on_programme: string | null
  quote_fr: string; source_id: string; quote_verified: boolean; review_status: string
  curation_rationale: string | null; reviewer_note: string | null
}
export interface Programme {
  id: string; name: string; scheme_scope: string | null; funding_type: string | null; summary_en: string | null
  benefit_en: string | null; availability: string; verification_state: string; sources: SourceRef[]
  requirements: Requirement[]; known_limitations: string[]; review_status: string
}
export interface CatalogueEntry {
  id: string; name: string; verification_state: string; review_status: string
  requirements: number; validated_requirements: number
}

export interface RankedProgramme {
  rank: number; programme_id: string; programme_name: string; outcome: Outcome; tier: number; tier_label: string
  open_items: number; blockers: number; reasons: string[]; recommended: boolean
}
export interface KeyDateItem { date: string; programme_id: string; programme_name: string; kind: string; label: string; quote_fr: string; source_url: string | null; basis: string }
export interface ProgrammePoint { programme_id: string; name: string; status: string; why: string[]; to_do: string[]; questions: string[]; next_steps: string[] }
export interface Brief {
  company: string; synthetic: boolean; as_of: string; snapshot_sha256: string; description: string
  facts: { label: string; value: string; provenance: string }[]
  discuss: ProgrammePoint[]; not_pursued: ProgrammePoint[]; key_dates: KeyDateItem[]
  ranking: RankedProgramme[]; ranking_note: string
}
export interface DraftCheck { paragraph: number; kind: string; detail: string }
export interface Draft {
  id: string; kind: string; status: 'provisional' | 'approved'; title: string; paragraphs: string[]; ai_paragraphs: string[]
  fact_keys: string[][]; missing_information: string[]; checks: DraftCheck[]; edited: boolean
  model: string | null; provider: string | null; prompt_tokens: number; completion_tokens: number; cached: boolean
  created_at: string; approved_at: string | null; stale: boolean
}
export interface Deliverables { brief: Brief; drafts: Draft[]; llm: LlmStatus }
