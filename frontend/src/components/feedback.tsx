type FeedbackProps = { title: string; description: string; actionLabel?: string }

export function EmptyState({ title, description, actionLabel }: FeedbackProps) {
  return <div className="feedback-state empty-state"><div className="feedback-icon" aria-hidden="true">○</div><div><h4>{title}</h4><p>{description}</p>{actionLabel && <button className="text-button" type="button">{actionLabel} <span aria-hidden="true">→</span></button>}</div></div>
}

export function LoadingState({ label = 'Loading' }: { label?: string }) {
  return <div className="feedback-state loading-state" role="status" aria-live="polite"><span className="spinner" aria-hidden="true" /><p>{label}<span className="visually-hidden">, please wait</span></p></div>
}

export function ErrorState({ title, description, actionLabel = 'Try again' }: FeedbackProps) {
  return <div className="feedback-state error-state" role="alert"><div className="feedback-icon error-icon" aria-hidden="true">!</div><div><h4>{title}</h4><p>{description}</p><button className="text-button" type="button">{actionLabel} <span aria-hidden="true">↗</span></button></div></div>
}
