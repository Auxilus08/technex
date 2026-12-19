import { appConfig } from './config'

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (init?.body) headers.set('content-type', 'application/json')
  let response: Response
  try {
    response = await fetch(`${appConfig.apiBaseUrl}${path}`, { ...init, headers })
  } catch {
    throw new Error(`Cannot reach EVOLVE API at ${appConfig.apiBaseUrl}. Check that the backend is running.`)
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const message = readErrorMessage(body)
    throw new Error(message || `Request failed (${response.status} ${response.statusText})`)
  }
  return response.json() as Promise<T>
}

function readErrorMessage(body: unknown): string | null {
  if (!body || typeof body !== 'object') return null
  const record = body as Record<string, unknown>
  if (typeof record.detail === 'string') return record.detail
  if (Array.isArray(record.detail)) {
    const details = record.detail.map(item => {
      if (!item || typeof item !== 'object') return null
      const cause = item as Record<string, unknown>
      const location = Array.isArray(cause.loc) ? cause.loc.filter(part => typeof part === 'string' || typeof part === 'number').join('.') : ''
      const message = typeof cause.msg === 'string' ? cause.msg : null
      return message ? `${location ? `${location}: ` : ''}${message}` : null
    }).filter((item): item is string => item !== null)
    if (details.length) return details.join('; ')
  }
  const error = record.error
  if (error && typeof error === 'object') {
    const details = error as Record<string, unknown>
    if (typeof details.message === 'string') {
      const causes = Array.isArray(details.details)
        ? details.details.map(item => {
            if (!item || typeof item !== 'object') return null
            const cause = item as Record<string, unknown>
            const field = typeof cause.field === 'string' ? cause.field : null
            const reason = typeof cause.reason === 'string' ? cause.reason : typeof cause.message === 'string' ? cause.message : null
            return field && reason ? `${field}: ${reason}` : reason
          }).filter((item): item is string => item !== null)
        : []
      return causes.length ? `${details.message} ${causes.join('; ')}` : details.message
    }
  }
  return null
}

export async function latestRun(): Promise<import('./types').PlanningRun | null> {
  try {
    return await api<import('./types').PlanningRun>('/planning-runs/latest')
  } catch (error) {
    if (error instanceof Error && error.message.includes('404')) return null
    throw error
  }
}
