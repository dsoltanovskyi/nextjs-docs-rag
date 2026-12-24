export type Source = { n: number; url: string; title: string }

/** Mirrors the events yielded by backend/app/answer.py. */
export type AskEvent =
  | { type: 'sources'; sources: Source[] }
  | { type: 'text'; text: string }
  | { type: 'citation'; n: number }
  | { type: 'error'; message: string }
  | { type: 'done'; total_ms: number; cost_usd: number }

// EventSource only supports GET, so the event stream is read by hand from fetch.
export async function ask(question: string, onEvent: (event: AskEvent) => void) {
  const response = await fetch('/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
  if (!response.ok || !response.body) {
    throw new Error(
      response.status === 429
        ? 'Too many requests, try again in a minute.'
        : `Request failed (${response.status}).`,
    )
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += value
    const messages = buffer.split('\n\n')
    buffer = messages.pop()! // the last piece may be incomplete
    for (const message of messages) {
      onEvent(JSON.parse(message.slice('data: '.length)))
    }
  }
}
