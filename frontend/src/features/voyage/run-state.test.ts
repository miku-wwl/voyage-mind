import { describe, expect, it } from 'vitest'
import type { AgentEvent } from './api'
import {
  displayedRunStatus,
  hasUnconfirmedUsage,
  mergeRunEvents,
  runLatency,
} from './run-state'

const interrupted = {
  status: 'failed',
  recovery_status: 'interrupted' as const,
  latency_ms: null,
  reserved_cost_usd: 0,
  unknown_cost_usd: 0,
}

describe('persisted run status', () => {
  it('keeps terminal interruptions and timeouts out of the running state', () => {
    expect(displayedRunStatus(interrupted)).toBe('interrupted')
    expect(runLatency(interrupted)).toBe('Not recorded')
    expect(
      displayedRunStatus({ ...interrupted, recovery_status: 'timed_out' })
    ).toBe('timed_out')
    expect(
      runLatency({ ...interrupted, status: 'queued', recovery_status: null })
    ).toBe('Waiting for a worker')
  })

  it('requires reconciliation when an interrupted request still has a budget hold', () => {
    const unresolved = { ...interrupted, unknown_cost_usd: 0.003 }
    expect(displayedRunStatus(unresolved)).toBe('recovery_required')
    expect(hasUnconfirmedUsage(unresolved)).toBe(true)
  })

  it('merges persisted events with a reconnect replay by durable event ID', () => {
    const event = (id: number): AgentEvent => ({
      id,
      type: 'tool.call',
      node: 'tools',
      message: 'Tool saved',
      created_at: '2026-12-10T00:00:00Z',
      data: {},
    })
    expect(
      mergeRunEvents([event(1), event(2)], [event(3), event(2)]).map(
        ({ id }) => id
      )
    ).toEqual([1, 2, 3])
  })
})
