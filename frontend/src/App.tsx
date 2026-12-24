import { useState, type FormEvent, type ReactNode } from 'react'
import Markdown from 'react-markdown'
import { ask, type AskEvent, type Source } from './api'

type Turn = {
  question: string
  answer: string
  sources: Source[]
  cited: number[]
  error?: string
  meta?: string
}

function apply(turn: Turn, event: AskEvent): Turn {
  switch (event.type) {
    case 'sources':
      return { ...turn, sources: event.sources }
    case 'text':
      return { ...turn, answer: turn.answer + event.text }
    case 'citation': {
      const source = turn.sources[event.n - 1]
      return {
        ...turn,
        answer: `${turn.answer} [\\[${event.n}\\]](${source.url})`,
        cited: [...turn.cited, event.n],
      }
    }
    case 'error':
      return { ...turn, error: event.message }
    case 'done':
      return { ...turn, meta: `${(event.total_ms / 1000).toFixed(1)} s · $${event.cost_usd.toFixed(4)}` }
  }
}

// Docs text contains site-relative links; point them at nextjs.org, open in a new tab.
const MarkdownLink = ({ href = '', children }: { href?: string; children?: ReactNode }) => (
  <a href={href.startsWith('/') ? `https://nextjs.org${href}` : href} target="_blank" rel="noreferrer">
    {children}
  </a>
)

export default function App() {
  const [turns, setTurns] = useState<Turn[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    const question = input.trim()
    if (question.length < 3 || busy) return
    setInput('')
    setBusy(true)
    setTurns((all) => [...all, { question, answer: '', sources: [], cited: [] }])

    const update = (change: (turn: Turn) => Turn) =>
      setTurns((all) => [...all.slice(0, -1), change(all[all.length - 1])])
    try {
      await ask(question, (event) => update((turn) => apply(turn, event)))
    } catch (error) {
      update((turn) => ({ ...turn, error: (error as Error).message }))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main>
      <h1>Next.js Docs Assistant</h1>
      <p className="hint">Each question is answered on its own, only from the Next.js documentation.</p>

      <div aria-live="polite">
        {turns.map((turn, i) => (
          <article key={i}>
            <h2>{turn.question}</h2>
            {!turn.answer && !turn.error && <p className="hint">Searching the docs…</p>}
            <Markdown components={{ a: MarkdownLink }} disallowedElements={['img']}>
              {turn.answer}
            </Markdown>
            {turn.error && <p className="error">{turn.error}</p>}
            {turn.sources.length > 0 && (
              <ol className="sources" aria-label="Sources">
                {turn.sources.map((s) => (
                  <li key={s.n} className={turn.cited.includes(s.n) ? 'cited' : ''}>
                    <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a>
                  </li>
                ))}
              </ol>
            )}
            {turn.meta && <p className="hint">{turn.meta}</p>}
          </article>
        ))}
      </div>

      <form onSubmit={submit}>
        <label htmlFor="question" className="sr-only">Question</label>
        <input
          id="question"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="How do I revalidate cached data?"
          minLength={3}
          maxLength={1000}
          required
          autoFocus
        />
        <button disabled={busy}>{busy ? 'Answering…' : 'Ask'}</button>
      </form>
    </main>
  )
}
