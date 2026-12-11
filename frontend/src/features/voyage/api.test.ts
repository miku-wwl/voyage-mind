import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, money } from './api'

afterEach(() => vi.unstubAllGlobals())

describe('VoyageMind API client', () => {
  it('creates a persisted trip through the product API', async () => {
    const trip = { id: 'trip-123', title: 'Auckland → Rotorua' }
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(trip), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(
      api.createTrip({ goal: 'Three days in Rotorua.' })
    ).resolves.toEqual(trip)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/trips',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ goal: 'Three days in Rotorua.' }),
        headers: { 'Content-Type': 'application/json' },
      })
    )
  })

  it('surfaces backend validation errors to the form layer', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ detail: 'end_date must be on or after start_date' }),
          {
            status: 422,
            headers: { 'Content-Type': 'application/json' },
          }
        )
      )
    )

    await expect(api.trip('trip-123')).rejects.toThrow(
      'end_date must be on or after start_date'
    )
  })

  it('formats minor currency units without floating point conversion at call sites', () => {
    expect(money(15325, 'NZD')).toBe(
      new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency: 'NZD',
      }).format(153.25)
    )
  })
})
