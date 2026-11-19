import { ApiError } from '../api/apiError'

export type WaitingStaleCode = 'answered' | 'superseded' | 'cleared'
export type WaitingRefusal =
  | { kind: 'stale'; code: WaitingStaleCode }
  | { kind: 'pending' }
  | { kind: 'uncertain' }
  | { kind: 'invalid' }
  | { kind: 'refused'; code: string; reason: string }
  | { kind: 'failed' }

function bodyOf(err: ApiError): { code?: unknown; error?: unknown } {
  try {
    const parsed: unknown = JSON.parse(err.body)
    return parsed && typeof parsed === 'object' ? parsed as { code?: unknown; error?: unknown } : {}
  } catch {
    return {}
  }
}

const STALE_CODES: ReadonlySet<string> = new Set(['answered', 'superseded', 'cleared'])

/** Map the answer and dismiss routes' response into the state the card shows. */
export function waitingRefusal(err: unknown): WaitingRefusal {
  if (!(err instanceof ApiError)) return { kind: 'failed' }
  const body = bodyOf(err)
  const code = typeof body.code === 'string' ? body.code : ''
  if (err.status === 409 && STALE_CODES.has(code)) return { kind: 'stale', code: code as WaitingStaleCode }
  if (err.status === 409 && code === 'answer_pending') return { kind: 'pending' }
  if (err.status === 409 && code === 'uncertain') return { kind: 'uncertain' }
  if (err.status === 400 && code === 'invalid_answer') return { kind: 'invalid' }
  if (code) return { kind: 'refused', code, reason: typeof body.error === 'string' ? body.error : '' }
  return { kind: 'failed' }
}
