import type { TripRequest } from './api'

type TripDemoId =
  | 'basic'
  | 'south-island'
  | 'infeasible'
  | 'replanning'
  | 'personalized'

function dateOffset(days: number): string {
  const value = new Date()
  value.setUTCDate(value.getUTCDate() + days)
  return value.toISOString().slice(0, 10)
}

function baseRequest(
  goal: string,
  origin: string,
  destination: string,
  days: number,
  duration: number
): TripRequest {
  return {
    goal,
    origin,
    destination,
    start_date: dateOffset(days),
    end_date: dateOffset(days + duration - 1),
    travellers: 2,
    currency: 'NZD',
    budget_total_minor: 180000,
    transportation: 'driving',
    planning_strategy: 'SINGLE_AGENT_LANGGRAPH',
    include_live_observations: false,
    reflection_rounds: 0,
    travel_style: 'balanced',
    accommodation_preference: 'flexible',
    max_daily_driving_minutes: 240,
    max_walking_distance_km: null,
    must_visit: [],
    excluded_places: [],
    additional_requirements: '',
    confirmed_preferences: [],
    inferred_assumptions: [],
  }
}

export function createDemoTripRequest(
  demo: string | undefined
): TripRequest | undefined {
  switch (demo as TripDemoId | undefined) {
    case 'basic':
      return {
        ...baseRequest(
          'Plan a simple two-day driving trip from Auckland to Rotorua under NZD 900.',
          'Auckland',
          'Rotorua',
          30,
          2
        ),
        budget_total_minor: 90000,
      }
    case 'south-island':
      return {
        ...baseRequest(
          'Plan a four-day South Island road trip from Christchurch to Queenstown, including Wānaka and limiting driving to four hours per day.',
          'Christchurch',
          'Queenstown',
          45,
          4
        ),
        budget_total_minor: 280000,
        travel_style: 'scenic and relaxed',
        must_visit: ['Wānaka'],
      }
    case 'infeasible':
      return {
        ...baseRequest(
          'Check whether a Christchurch to Queenstown trip can fit into one day with a strict 30-minute daily driving limit.',
          'Christchurch',
          'Queenstown',
          60,
          1
        ),
        budget_total_minor: 30000,
        max_daily_driving_minutes: 30,
        additional_requirements:
          'If the route cannot satisfy the time limit, report the conflict instead of relaxing it.',
      }
    case 'replanning':
      return {
        ...baseRequest(
          'Plan a three-day Auckland to Rotorua trip with a flexible second day so I can revise the itinerary if a route or destination becomes unavailable.',
          'Auckland',
          'Rotorua',
          75,
          3
        ),
        budget_total_minor: 120000,
        additional_requirements:
          'After the first plan is saved, create a revised request to demonstrate the local replanning workflow.',
      }
    case 'personalized':
      return {
        ...baseRequest(
          'Plan a relaxed four-day trip from Christchurch to Queenstown, taking my saved confirmed preferences into account.',
          'Christchurch',
          'Queenstown',
          90,
          4
        ),
        budget_total_minor: 260000,
        travel_style: 'scenic and relaxed',
        confirmed_preferences: [
          'preferred_transportation="driving"',
          'travel_style="scenic and relaxed"',
          'preferred_destinations=["Wānaka"]',
        ],
        must_visit: ['Wānaka'],
      }
    default:
      return undefined
  }
}
