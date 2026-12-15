// Static build: runs GrantPilot's Python backend (app.static_api) in Pyodide, off the main thread.
// Cases are stored in a SQLite file kept in this browser's IndexedDB; nothing is sent to any server.
// Pyodide and its packages come from the jsDelivr CDN (pinned version).

const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/'

export type WorkerRequest =
  | { id: number; kind: 'init'; base: string }
  | { id: number; kind: 'call'; method: string; path: string; query: Record<string, string>; body: string | null }
export type WorkerResponse =
  | { id: number; ok: true; result: string }
  | { id: number; ok: false; error: string }
  | { id: -1; progress: string }

interface PyodideFS {
  mkdirTree(path: string): void
  mount(type: unknown, opts: object, path: string): void
  syncfs(populate: boolean, cb: (err: unknown) => void): void
  filesystems: { IDBFS: unknown }
}
interface Pyodide {
  FS: PyodideFS
  loadPackage(names: string[], opts?: object): Promise<void>
  pyimport(name: string): { install(url: string): Promise<void> }
  unpackArchive(buffer: ArrayBuffer, format: string, opts?: object): void
  runPython(code: string): void
  globals: { get(name: string): StaticApi }
  toPy(obj: unknown): unknown
}
interface StaticApi { handle(method: string, path: string, query: unknown, body: string | null): string }

interface WorkerScope {
  postMessage(message: WorkerResponse): void
  addEventListener(type: "message", listener: (e: MessageEvent<WorkerRequest>) => void): void
}
const ctx = self as unknown as WorkerScope
let py: Pyodide | null = null
let api: StaticApi | null = null
let queue: Promise<unknown> = Promise.resolve()

const progress = (text: string) => ctx.postMessage({ id: -1, progress: text } satisfies WorkerResponse)
const syncfs = (populate: boolean) =>
  new Promise<void>((resolve, reject) => py!.FS.syncfs(populate, err => (err ? reject(err) : resolve())))

async function fetchOk(url: string): Promise<Response> {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`Could not load ${url} (HTTP ${r.status})`)
  return r
}

async function init(base: string): Promise<string> {
  progress('Downloading the Python runtime (about 15 MB, first visit only)…')
  const mod = await import(/* @vite-ignore */ `${PYODIDE}pyodide.mjs`)
  py = (await mod.loadPyodide({ indexURL: PYODIDE })) as Pyodide
  progress('Loading libraries…')
  await py.loadPackage(['pydantic', 'sqlalchemy', 'jinja2', 'micropip'], { messageCallback: () => undefined })
  const manifest = await (await fetchOk(`${base}py/manifest.json`)).json()
  await py.pyimport('micropip').install(`${base}py/${manifest.sqlmodel_wheel}`)
  py.unpackArchive(await (await fetchOk(`${base}py/grantpilot.zip`)).arrayBuffer(), 'zip', { extractDir: '/gp' })
  py.FS.mkdirTree('/data')
  py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data')
  await syncfs(true)
  progress('Starting GrantPilot…')
  py.runPython("import sys\nsys.path.insert(0, '/gp/backend')\nfrom app.static_api import StaticAPI\n_api = StaticAPI('/data')")
  api = py.globals.get('_api')
  return 'ready'
}

async function call(method: string, path: string, query: Record<string, string>, body: string | null): Promise<string> {
  if (!api || !py) throw new Error('The in-browser engine is not ready.')
  const result = api.handle(method, path, py.toPy(query), body)
  if (method !== 'GET') await syncfs(false)  // persist cases to IndexedDB after every change
  return result
}

ctx.addEventListener('message', (e: MessageEvent<WorkerRequest>) => {
  const req = e.data
  // One request at a time: SQLite and the IndexedDB sync are not re-entrant.
  queue = queue.then(async () => {
    try {
      const result = req.kind === 'init' ? await init(req.base) : await call(req.method, req.path, req.query, req.body)
      ctx.postMessage({ id: req.id, ok: true, result } satisfies WorkerResponse)
    } catch (err) {
      ctx.postMessage({ id: req.id, ok: false, error: err instanceof Error ? err.message : String(err) } satisfies WorkerResponse)
    }
  })
})
