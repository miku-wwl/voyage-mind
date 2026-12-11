import type { AgentEvent, AgentRun } from './api'

type RuntimeState = Pick<
  AgentRun,
  | 'status'
  | 'recovery_status'
  | 'latency_ms'
  | 'reserved_cost_usd'
  | 'unknown_cost_usd'
>

export const terminalRunStatuses = new Set([
  'completed',
  'failed',
  'cancelled',
  'awaiting_clarification',
])

export function hasUnconfirmedUsage(run: RuntimeState) {
  return (
    terminalRunStatuses.has(run.status) &&
    (run.reserved_cost_usd > 0 || run.unknown_cost_usd > 0)
  )
}

export function displayedRunStatus(run: RuntimeState) {
  if (hasUnconfirmedUsage(run)) return 'recovery_required'
  if (
    run.recovery_status === 'timed_out' ||
    run.recovery_status === 'interrupted'
  )
    return run.recovery_status
  return run.status
}

export function runLatency(run: RuntimeState) {
  if (run.latency_ms !== null) return `${run.latency_ms} ms`
  if (run.status === 'queued') return 'Waiting for a worker'
  if (run.status === 'running') return 'In progress'
  return 'Not recorded'
}

export function mergeRunEvents(stored: AgentEvent[], streamed: AgentEvent[]) {
  const events = new Map(stored.map((event) => [event.id, event]))
  for (const event of streamed) events.set(event.id, event)
  return [...events.values()].sort((a, b) => a.id - b.id)
}
