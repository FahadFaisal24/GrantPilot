// Main-thread side of the static build: sends API requests to the Pyodide worker.
import type { WorkerRequest, WorkerResponse } from './pyworker'

export interface StaticFile { content: string; media_type: string; filename: string }
export interface StaticResult { status: number; json?: unknown; file?: StaticFile }

type Listener = (state: { ready: boolean; progress: string; error: string | null }) => void

let worker: Worker | null = null
let seq = 0
let ready: Promise<void> | null = null
const pending = new Map<number, { resolve: (v: string) => void; reject: (e: Error) => void }>()
const listeners = new Set<Listener>()
let state = { ready: false, progress: 'Starting…', error: null as string | null }

function emit(patch: Partial<typeof state>) {
  state = { ...state, ...patch }
  listeners.forEach(l => l(state))
}

export function onEngineState(l: Listener): () => void {
  listeners.add(l)
  l(state)
  return () => { listeners.delete(l) }
}

type WithoutId<T> = T extends unknown ? Omit<T, 'id'> : never

function send(msg: WithoutId<WorkerRequest>): Promise<string> {
  const id = ++seq
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject })
    worker!.postMessage({ ...msg, id } as WorkerRequest)
  })
}

function start(): Promise<void> {
  if (ready) return ready
  worker = new Worker(new URL('./pyworker.ts', import.meta.url), { type: 'module' })
  worker.onmessage = (e: MessageEvent<WorkerResponse>) => {
    const m = e.data
    if ('progress' in m) { emit({ progress: m.progress }); return }
    const p = pending.get(m.id)
    if (!p) return
    pending.delete(m.id)
    if (m.ok) p.resolve(m.result)
    else p.reject(new Error(m.error))
  }
  const base = new URL('.', document.baseURI).href
  ready = send({ kind: 'init', base }).then(
    () => emit({ ready: true, progress: 'Ready' }),
    (err: Error) => {
      emit({ error: `The in-browser engine could not start: ${err.message}` })
      throw err
    })
  return ready
}

export async function staticCall(method: string, path: string, query: Record<string, string> = {},
                                 body: string | null = null): Promise<StaticResult> {
  await start()
  return JSON.parse(await send({ kind: 'call', method, path, query, body })) as StaticResult
}
