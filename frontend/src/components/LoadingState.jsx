export default function LoadingState({ message = "Loading data..." }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex flex-col items-center justify-center rounded-xl border border-tm-border bg-tm-card px-6 py-12 text-center"
    >
      <progress aria-label={message} className="loading-spinner" />
      <p className="mt-3 text-sm text-tm-muted">{message}</p>
    </div>
  );
}
