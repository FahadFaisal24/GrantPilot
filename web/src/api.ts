import type { AppConfig, AssessorRun, Audit, CaseView, CatalogueEntry, Deliverables, Draft, FieldSpec, Programme } from './types'

import { staticCall, type StaticFile } from './static/client'

/** Static build (GitHub Pages): the Python backend runs in the browser instead of on a server. */
export const STATIC = import.meta.env.VITE_STATIC === '1'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

function errorMessage(body: unknown, fallback: string): string {
  const d = (body as { detail?: unknown } | null)?.detail
  const msg = typeof d === 'string' ? d : Array.isArray(d) ? d.map((x: { msg?: string }) => x.msg).join('; ') : fallback
  return msg || fallback
}

async function call<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {}
  if (STATIC) {
    let r
    try {
      r = await staticCall((rest.method ?? 'GET').toUpperCase(), path, {}, json !== undefined ? JSON.stringify(json) : null)
    } catch (e) {
      throw new ApiError(0, (e as Error).message)
    }
    if (r.status === 204) return undefined as T
    if (r.status >= 400) throw new ApiError(r.status, errorMessage(r.json, `Error ${r.status}`))
    return r.json as T
  }
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      ...rest,
      headers: json !== undefined ? { 'content-type': 'application/json' } : undefined,
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the GrantPilot backend. Is it running on port 8000?')
  }
  if (res.status === 204) return undefined as T
  const body = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new ApiError(res.status, errorMessage(body, res.statusText || `HTTP ${res.status}`))
  }
  return body as T
}

export const api = {
  config: () => call<AppConfig>('/config'),
  fields: () => call<FieldSpec[]>('/profile-fields'),
  catalogue: () => call<CatalogueEntry[]>('/catalogue'),
  programme: (id: string) => call<Programme>(`/catalogue/${id}`),
  reviewRule: (rid: string, status: string, note?: string) =>
    call<{ programme: Programme }>(`/catalogue/requirements/${rid}/review`, { method: 'POST', json: { status, note } }),

  createDemo: () => call<CaseView>('/cases/demo', { method: 'POST', json: {} }),
  createCase: (display_name: string, description: string, values: Record<string, unknown>) =>
    call<CaseView>('/cases', { method: 'POST', json: { display_name, description, values } }),
  getCase: (id: string) => call<CaseView>(`/cases/${id}`),
  updateProfile: (id: string, body: { values?: Record<string, unknown>; description?: string; display_name?: string }) =>
    call<CaseView>(`/cases/${id}/profile`, { method: 'PATCH', json: body }),
  runAi: (id: string) => call<{ run: AssessorRun; case: CaseView }>(`/cases/${id}/qualitative`, { method: 'POST' }),
  approve: (id: string, rid: string, note?: string) =>
    call<CaseView>(`/cases/${id}/assessments/${rid}/approve`, { method: 'POST', json: { note } }),
  override: (id: string, rid: string, status: string, note: string) =>
    call<CaseView>(`/cases/${id}/assessments/${rid}/override`, { method: 'POST', json: { status, note } }),
  reset: (id: string, rid: string) => call<CaseView>(`/cases/${id}/assessments/${rid}`, { method: 'DELETE' }),
  confirm: (id: string) => call<{ case: CaseView }>(`/cases/${id}/confirm`, { method: 'POST' }),
  audit: (id: string) => call<Audit>(`/cases/${id}/audit`),
  deleteCase: (id: string) => call<void>(`/cases/${id}`, { method: 'DELETE' }),
  deliverables: (id: string) => call<Deliverables>(`/cases/${id}/deliverables`),
  newDraft: (id: string) => call<Draft>(`/cases/${id}/drafts`, { method: 'POST' }),
  editDraft: (id: string, did: string, title: string, paragraphs: string[]) =>
    call<Draft>(`/cases/${id}/drafts/${did}`, { method: 'PATCH', json: { title, paragraphs } }),
  approveDraft: (id: string, did: string) => call<Draft>(`/cases/${id}/drafts/${did}/approve`, { method: 'POST' }),
  deleteDraft: (id: string, did: string) => call<void>(`/cases/${id}/drafts/${did}`, { method: 'DELETE' }),
  exportUrl: (id: string, fmt: 'md' | 'html' | 'ics', download = true, personal = false) =>
    `/api/cases/${id}/export.${fmt}?download=${download}&personal=${personal}`,
  /** Static build only: the export is generated in the browser. */
  exportFile: async (id: string, fmt: 'md' | 'html' | 'ics', personal = false): Promise<StaticFile> => {
    const r = await staticCall('GET', `/cases/${id}/export.${fmt}`, { personal: String(personal) })
    if (!r.file) throw new ApiError(r.status, errorMessage(r.json, `Error ${r.status}`))
    return r.file
  },
}

/** Case ids are remembered only in this browser (no server-side case list). */
const KEY = 'grantpilot.cases'
export interface SavedCase { id: string; name: string; savedAt: string }
export const savedCases = {
  list: (): SavedCase[] => { try { return JSON.parse(localStorage.getItem(KEY) ?? '[]') } catch { return [] } },
  add(c: SavedCase) { localStorage.setItem(KEY, JSON.stringify([c, ...this.list().filter(x => x.id !== c.id)].slice(0, 20))) },
  remove(id: string) { localStorage.setItem(KEY, JSON.stringify(this.list().filter(x => x.id !== id))) },
}
