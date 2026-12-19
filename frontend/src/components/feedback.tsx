import { Icon } from './Ui'

export function LoadingState({ label = 'Loading' }: { label?: string }) {
  return <div className="feedback-state loading-state" role="status" aria-live="polite"><span className="spinner" aria-hidden="true" /><p>{label}</p></div>
}

export function ErrorState({ title, description, onRetry }: { title: string; description: string; onRetry?: () => void }) {
  return <div className="feedback-state error-state" role="alert"><span className="error-mark" aria-hidden="true">!</span><div><h3>{title}</h3><p>{description}</p>{onRetry && <button className="button secondary small" type="button" onClick={onRetry}><Icon name="refresh" size={15} />Try again</button>}</div></div>
}
