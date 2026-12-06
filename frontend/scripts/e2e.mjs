import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { chromium } from 'playwright'

const baseUrl = process.env.VOYAGEMIND_E2E_BASE_URL ?? 'http://127.0.0.1:5173'
const outputDir = process.env.VOYAGEMIND_E2E_OUTPUT ?? 'test-results/e2e'
await mkdir(outputDir, { recursive: true })

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: 'light' })
const consoleErrors = []
page.on('console', (message) => { if (message.type() === 'error') consoleErrors.push(message.text()) })
page.on('pageerror', (error) => consoleErrors.push(error.message))

async function waitForTripStatus(tripId, status) {
  const tripHandle = await page.waitForFunction(async ({ tripId: id, status: expected }) => {
    const response = await fetch(`/api/trips/${id}`, { cache: 'no-store' })
    if (!response.ok) return false
    const trip = await response.json()
    if (trip.status !== expected) return false
    return expected !== 'planned' || (Array.isArray(trip.itinerary?.days) && trip.itinerary.days.length > 0) ? trip : false
  }, { tripId, status }, { timeout: 120_000 })
  return tripHandle.jsonValue()
}

async function responseJson(path) {
  const result = await page.evaluate(async (apiPath) => {
    const response = await fetch(`/api${apiPath}`, { cache: 'no-store' })
    return { status: response.status, body: await response.json() }
  }, path)
  assert.equal(result.status, 200, `${path} returned ${result.status}`)
  return result.body
}

try {
  await page.goto(baseUrl, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Overview' }).waitFor()
  assert.equal(await page.getByText('VoyageMind · Local research mode').count(), 1)
  await page.screenshot({ path: `${outputDir}/overview-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/new-trip`, { waitUntil: 'networkidle' })
  await page.getByLabel('Travel goal').fill('Plan three days from Auckland to Rotorua under NZD 3,000, with no more than four hours of driving per day.')
  await page.getByLabel('Origin').fill('Auckland')
  await page.getByLabel('Destination or region').fill('Rotorua')
  await page.getByLabel('Start date').fill('2027-01-10')
  await page.getByLabel('End date').fill('2027-01-12')
  await page.getByLabel('Travellers').fill('1')
  await page.getByLabel('Total budget').fill('3000')
  await page.getByLabel('Max daily driving (minutes)').fill('240')
  await page.getByLabel('Must visit (comma separated)').fill('Rotorua')
  await page.getByRole('button', { name: 'Save and start planning' }).click()
  await page.waitForURL(/\/trips\/[0-9a-f-]+\?workspace=1/i)
  const tripId = new URL(page.url()).pathname.split('/').at(-1)
  assert.ok(tripId)
  const observedTrip = await waitForTripStatus(tripId, 'planned')

  const initialTrip = await responseJson(`/trips/${tripId}`)
  if (observedTrip.itinerary && !initialTrip.itinerary) {
    const runs = await responseJson(`/runs?trip_id=${tripId}`)
    const revisions = await responseJson(`/trips/${tripId}/revisions`)
    console.error(JSON.stringify({
      diagnostic: 'Trip lost its itinerary between API reads',
      observed: { status: observedTrip.status, revision: observedTrip.current_revision, days: observedTrip.itinerary.days.length },
      current: { status: initialTrip.status, revision: initialTrip.current_revision, itinerary: initialTrip.itinerary },
      runs: runs.items.map((run) => ({ id: run.id, status: run.status, revision: run.trip_revision, failure_reason: run.failure_reason })),
      revisions: revisions.map((revision) => ({ revision_number: revision.revision_number, has_itinerary: Boolean(revision.itinerary) })),
    }))
  }
  assert.equal(initialTrip.current_revision, 1)
  assert.ok(initialTrip.itinerary, 'Planned trip should include its persisted itinerary')
  assert.equal(initialTrip.itinerary.days.length, 3)
  assert.equal(initialTrip.itinerary.total_budget_minor, initialTrip.itinerary.days.reduce((total, day) => total + day.estimated_budget_minor, 0))
  assert.ok(initialTrip.itinerary.days[0].accommodation)
  assert.ok(initialTrip.itinerary.geojson.features.length >= 3)
  assert.ok(initialTrip.itinerary.constraint_checks.every((check) => check.passed))

  const runs = await responseJson(`/runs?trip_id=${tripId}`)
  const firstRun = runs.items[0]
  assert.equal(firstRun.status, 'completed')
  assert.ok(firstRun.tool_call_count >= 3)
  const runDetail = await responseJson(`/runs/${firstRun.id}`)
  assert.ok(runDetail.tool_calls.length >= 3)
  assert.equal(runDetail.input_tokens, null)
  assert.equal(runDetail.estimated_cost_usd, null)
  const eventResponse = await page.request.get(`${baseUrl}/api/runs/${firstRun.id}/events?after=0`)
  const persistedEvents = await eventResponse.text()
  assert.match(persistedEvents, /event: tool\.call/)
  assert.match(persistedEvents, /event: validation\.completed/)

  await page.reload({ waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Daily itinerary' }).waitFor()
  await page.getByText('Connected to persisted SSE').waitFor()
  await page.getByRole('heading', { name: 'Accommodation estimates' }).waitFor()
  await page.getByRole('heading', { name: 'Constraint checks' }).waitFor()
  await page.getByRole('heading', { name: 'Sources and assumptions' }).waitFor()
  await page.screenshot({ path: `${outputDir}/trip-workspace-desktop-light.png`, fullPage: true })

  await page.getByLabel('Budget (NZD)').fill('3500')
  await page.getByRole('button', { name: 'Save revision & replan' }).click()
  await page.getByText('New revision saved and planning restarted.').waitFor({ timeout: 20_000 })
  await page.waitForFunction(async (id) => {
    const response = await fetch(`/api/trips/${id}`, { cache: 'no-store' })
    const trip = await response.json()
    return trip.current_revision === 2 && trip.status === 'planned' && Array.isArray(trip.itinerary?.days) && trip.itinerary.days.length > 0
  }, tripId, { timeout: 120_000 })
  await page.reload({ waitUntil: 'networkidle' })
  await page.getByText('Revision 1').waitFor()
  await page.getByText('Revision 2').waitFor()
  const revisedTrip = await responseJson(`/trips/${tripId}`)
  assert.equal(revisedTrip.current_revision, 2)
  assert.equal(revisedTrip.request.budget_total_minor, 350000)
  assert.equal((await responseJson(`/trips/${tripId}/revisions`)).length, 2)
  await page.screenshot({ path: `${outputDir}/trip-revision-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/new-trip`, { waitUntil: 'networkidle' })
  await page.getByLabel('Travel goal').fill('Try an Auckland to Queenstown road trip with no more than three hours of driving in a day.')
  await page.getByLabel('Origin').fill('Auckland')
  await page.getByLabel('Destination or region').fill('Queenstown')
  await page.getByLabel('Start date').fill('2027-02-01')
  await page.getByLabel('End date').fill('2027-02-03')
  await page.getByLabel('Total budget').fill('25000')
  await page.getByLabel('Max daily driving (minutes)').fill('180')
  await page.getByRole('button', { name: 'Save and start planning' }).click()
  await page.waitForURL(/\/trips\/[0-9a-f-]+\?workspace=1/i)
  const infeasibleTripId = new URL(page.url()).pathname.split('/').at(-1)
  assert.ok(infeasibleTripId)
  await waitForTripStatus(infeasibleTripId, 'infeasible')
  await page.getByText('No feasible plan').waitFor()
  const infeasibleTrip = await responseJson(`/trips/${infeasibleTripId}`)
  assert.equal(infeasibleTrip.status, 'infeasible')
  const infeasibleRuns = await responseJson(`/runs?trip_id=${infeasibleTripId}`)
  assert.equal(infeasibleRuns.items[0].status, 'failed')
  assert.match(infeasibleRuns.items[0].failure_reason, /driving limit/i)
  await page.screenshot({ path: `${outputDir}/trip-infeasible-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/trips`, { waitUntil: 'networkidle' })
  await page.getByLabel('Search trips').fill('Rotorua')
  await page.getByRole('link', { name: 'Auckland → Rotorua' }).waitFor()
  assert.ok((await responseJson(`/trips?search=Rotorua`)).items.some((trip) => trip.id === tripId))

  await page.goto(`${baseUrl}/places`, { waitUntil: 'networkidle' })
  await page.getByLabel('Search places').fill('Wānaka')
  await page.getByRole('button', { name: 'Prefer' }).click()
  await page.getByText('Place saved.').waitFor({ timeout: 10_000 })
  const savedPlaces = await responseJson('/saved-places')
  assert.ok(savedPlaces.some((item) => item.place.city === 'Wānaka' && item.preference_type === 'PREFERRED'))
  await page.screenshot({ path: `${outputDir}/saved-places-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/memory`, { waitUntil: 'networkidle' })
  await page.getByLabel('Preference key').selectOption('preferred_destinations')
  await page.getByLabel('Value').fill('Queenstown, Wānaka')
  await page.getByLabel('Source type').selectOption('CONFIRMED_LONG_TERM_MEMORY')
  await page.getByRole('button', { name: 'Save preference' }).click()
  await page.getByText('Preference saved.').waitFor({ timeout: 10_000 })
  const preferences = await responseJson('/preferences')
  assert.ok(preferences.some((item) => item.key === 'preferred_destinations' && item.active))

  await page.goto(`${baseUrl}/new-trip`, { waitUntil: 'networkidle' })
  assert.equal(await page.getByLabel('Currency').inputValue(), 'NZD')
  await page.getByRole('button', { name: 'Save as draft' }).click()
  await page.waitForURL(/\/trips\/[0-9a-f-]+$/i)
  const preferenceTripId = new URL(page.url()).pathname.split('/').at(-1)
  const preferenceTrip = await responseJson(`/trips/${preferenceTripId}`)
  assert.ok(preferenceTrip.request.confirmed_preferences.some((value) => value.includes('preferred_destinations')))

  await page.goto(`${baseUrl}/settings`, { waitUntil: 'networkidle' })
  await page.getByLabel('Default currency').selectOption('AUD')
  await page.getByRole('button', { name: 'Save default currency' }).click()
  await page.getByText('Default currency saved.').waitFor({ timeout: 10_000 })
  assert.equal((await responseJson('/settings')).default_currency, 'AUD')
  await page.getByRole('button', { name: 'Dark' }).click()
  await page.waitForFunction(() => document.documentElement.classList.contains('dark'))
  await page.screenshot({ path: `${outputDir}/settings-desktop-dark.png`, fullPage: true })
  await page.getByRole('button', { name: 'Light' }).click()
  await page.waitForFunction(() => document.documentElement.classList.contains('light'))

  await page.goto(`${baseUrl}/new-trip`, { waitUntil: 'networkidle' })
  assert.equal(await page.getByLabel('Currency').inputValue(), 'AUD')

  await page.goto(`${baseUrl}/agent-activity`, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Agent activity' }).waitFor()
  await page.getByText('FIXTURE_MODEL').waitFor()
  await page.screenshot({ path: `${outputDir}/agent-activity-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/evaluation`, { waitUntil: 'networkidle' })
  await page.getByLabel('Evaluation strategy').selectOption('LANGGRAPH_FIXTURE_AGENT')
  await page.getByRole('button', { name: 'Run evaluation' }).click()
  await page.getByText('Evaluation run started.').waitFor({ timeout: 10_000 })
  await page.getByText('30 scenarios', { exact: false }).waitFor({ timeout: 180_000 })
  const evaluations = await responseJson('/evaluations')
  const evaluationId = evaluations.items[0].id
  await page.waitForFunction(async (id) => {
    const response = await fetch(`/api/evaluations/${id}`)
    const evaluation = await response.json()
    return evaluation.status === 'completed'
  }, evaluationId, { timeout: 180_000 })
  const evaluation = await responseJson(`/evaluations/${evaluationId}`)
  assert.equal(evaluation.summary.scenario_count, 30)
  assert.equal(evaluation.results.length, 30)
  assert.ok(evaluation.results.every((result) => result.metrics.task_success))
  await page.screenshot({ path: `${outputDir}/evaluation-desktop-light.png`, fullPage: true })

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(baseUrl, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Overview' }).waitFor()
  const hasHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
  assert.equal(hasHorizontalOverflow, false, 'Mobile Overview should not overflow horizontally')
  await page.screenshot({ path: `${outputDir}/overview-mobile-light.png`, fullPage: true })

  assert.deepEqual(consoleErrors, [], `Browser console errors: ${consoleErrors.join(' | ')}`)
  await writeFile(`${outputDir}/e2e-state.json`, JSON.stringify({ tripId, firstRunId: firstRun.id, infeasibleTripId, evaluationId }, null, 2))
  console.log(JSON.stringify({ status: 'passed', tripId, firstRunId: firstRun.id, infeasibleTripId, evaluationId, screenshotDirectory: outputDir }))
} finally {
  await browser.close()
}
