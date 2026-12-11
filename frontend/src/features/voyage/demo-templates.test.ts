import { describe, expect, it } from 'vitest'
import { createDemoTripRequest } from './demo-templates'

describe('demonstration trip templates', () => {
  it('creates the basic Auckland to Rotorua request without saving it', () => {
    const request = createDemoTripRequest('basic')

    expect(request).toBeDefined()
    if (!request?.start_date || !request.end_date)
      throw new Error('The demo should include a travel date range.')
    expect(request).toMatchObject({
      origin: 'Auckland',
      destination: 'Rotorua',
      travellers: 2,
      currency: 'NZD',
      budget_total_minor: 90000,
    })
    expect(Date.parse(request.end_date) - Date.parse(request.start_date)).toBe(
      86_400_000
    )
  })

  it('preserves the impossible driving constraint and asks the planner to report it', () => {
    expect(createDemoTripRequest('infeasible')).toMatchObject({
      origin: 'Christchurch',
      destination: 'Queenstown',
      max_daily_driving_minutes: 30,
      additional_requirements: expect.stringContaining('report the conflict'),
    })
  })

  it('carries explicit confirmed preferences in the personalized template', () => {
    expect(createDemoTripRequest('personalized')).toMatchObject({
      confirmed_preferences: expect.arrayContaining([
        'travel_style="scenic and relaxed"',
      ]),
      must_visit: ['Wānaka'],
    })
  })

  it('does not construct a request for an unknown template', () => {
    expect(createDemoTripRequest('unsupported')).toBeUndefined()
  })
})
