import type { ReactNode } from 'react'
import type { SourceRef } from '../types'

export function Badge({ tone, children, title }: { tone: string; children: ReactNode; title?: string }) {
  return <span className={`badge tone-${tone}`} title={title}>{children}</span>
}

export function ErrorBox({ error, onClose }: { error: string | null; onClose?: () => void }) {
  if (!error) return null
  return (
    <div className="alert tone-bad" role="alert">
      <span>{error}</span>
      {onClose && <button className="link" onClick={onClose} aria-label="Dismiss">Dismiss</button>}
    </div>
  )
}

export function Quote({ text, source }: { text: string; source?: SourceRef }) {
  return (
    <figure className="quote">
      <blockquote lang="fr">« {text} »</blockquote>
      {source && (
        <figcaption>
          Official source: <a href={source.url} target="_blank" rel="noreferrer">{source.authority}</a>
          {source.retrieved_at && <> · captured {source.retrieved_at.slice(0, 10)}</>}
          {source.text_sha256 && <> · <span className="mono" title="SHA-256 of the stored snapshot">{source.text_sha256.slice(0, 12)}</span></>}
        </figcaption>
      )}
    </figure>
  )
}

/** Highlights verified evidence quotes inside the founder's description. */
export function Highlighted({ text, quotes }: { text: string; quotes: string[] }) {
  const lower = text.toLowerCase()
  const ranges: [number, number][] = []
  for (const q of quotes) {
    const i = lower.indexOf(q.toLowerCase().trim())
    if (i >= 0) ranges.push([i, i + q.trim().length])
  }
  ranges.sort((a, b) => a[0] - b[0])
  const parts: ReactNode[] = []
  let pos = 0
  ranges.forEach(([s, e], k) => {
    if (s < pos) return
    parts.push(text.slice(pos, s), <mark key={k}>{text.slice(s, e)}</mark>)
    pos = e
  })
  parts.push(text.slice(pos))
  return <p className="description">{parts}</p>
}

export function Spinner({ label }: { label: string }) {
  return <span className="spinner" role="status"><span className="dot" aria-hidden />{label}</span>
}
