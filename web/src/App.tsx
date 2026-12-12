import { useEffect, useState } from 'react'
import { api } from './api'
import type { AppConfig } from './types'
import Home from './pages/Home'
import CasePage from './pages/CasePage'
import CataloguePage from './pages/CataloguePage'

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const on = () => setHash(window.location.hash)
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return hash
}



export default function App() {
  const hash = useHash()
  const [config, setConfig] = useState<AppConfig | null>(null)
  const [offline, setOffline] = useState(false)
  useEffect(() => { api.config().then(setConfig).catch(() => setOffline(true)) }, [])

  const caseMatch = hash.match(/^#\/case\/([\w-]+)(?:\/(\w+))?/)
  const progMatch = hash.match(/^#\/catalogue\/([\w-]+)/)
  let page
  if (caseMatch) page = <CasePage key={caseMatch[1]} caseId={caseMatch[1]} config={config} initialTab={caseMatch[2]} />
  else if (hash.startsWith('#/catalogue')) page = <CataloguePage config={config} initial={progMatch?.[1]} />
  else page = <Home />

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">GrantPilot</a>
        <nav>
          <a href="#/" className={!caseMatch && !hash.startsWith('#/catalogue') ? 'active' : ''}>Cases</a>
          <a href="#/catalogue" className={hash.startsWith('#/catalogue') ? 'active' : ''}>Programme rules</a>
        </nav>
        <span className="llm" title="AI provider used for qualitative criteria (optional)">
          {config ? (config.llm.configured ? `AI: ${config.llm.provider} · ${config.llm.primary_model ?? ''}` : 'AI off: deterministic checks only') : ''}
        </span>
      </header>
      {offline && (
        <div className="alert tone-bad container" role="alert">
          Cannot reach the GrantPilot backend. Start it with <code>uvicorn app.main:app --port 8000</code> from <code>backend/</code>.
        </div>
      )}
      {config?.public_demo && (
        <div className="alert tone-warn container" role="note">
          <span><b>Public demo.</b> Please use the fictional demo or invented data: do not enter real personal or company
            information. Cases are deleted automatically after {config.retention_hours ?? 24} hours of inactivity, and whenever the
            free server restarts. AI steps have a shared daily allowance.</span>
        </div>
      )}
      <main className="container">{page}</main>
      <footer className="container footer">
        GrantPilot gives preliminary indications based on verbatim quotes from official sources. It is not legal, tax or
        financial advice and does not guarantee eligibility or funding. Always check the official rules before applying.
        Built with AI assistance; see the AI Disclosure in the repository.
      </footer>
    </div>
  )
}
