import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { chromium } from 'playwright'

const baseUrl = process.env.VOYAGEMIND_E2E_BASE_URL ?? 'http://127.0.0.1:5173'
const outputDir = process.env.VOYAGEMIND_E2E_OUTPUT ?? 'test-results/e2e'
const expectResearchEvidence = process.env.VOYAGEMIND_EXPECT_RESEARCH_EVIDENCE === 'true'
await mkdir(outputDir, { recursive: true })

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: 'light' })
const consoleErrors = []
page.on('console', (message) => { if (message.type() === 'error') consoleErrors.push(message.text()) })
page.on('pageerror', (error) => consoleErrors.push(error.message))

async function waitForTripStatus(tripId, status, revision = 1) {
  const deadline = Date.now() + 120_000
  let lastTrip = null
  while (Date.now() < deadline) {
    lastTrip = await page.evaluate(async (id) => {
      const response = await fetch(`/api/trips/${id}`, { cache: 'no-store' })
      return response.ok ? response.json() : null
    }, tripId)
    const itineraryReady = status !== 'planned' || (Array.isArray(lastTrip?.itinerary?.days) && lastTrip.itinerary.days.length > 0)
    if (lastTrip?.status === status && lastTrip.current_revision === revision && itineraryReady) return lastTrip
    await page.waitForTimeout(300)
  }
  throw new Error(`Timed out waiting for trip ${tripId} to reach ${status} at revision ${revision}; last state: ${JSON.stringify({ status: lastTrip?.status, revision: lastTrip?.current_revision, has_itinerary: Boolean(lastTrip?.itinerary) })}`)
}

async function responseJson(path) {
  const result = await page.evaluate(async (apiPath) => {
    const response = await fetch(`/api${apiPath}`, { cache: 'no-store' })
    return { status: response.status, body: await response.json() }
  }, path)
  assert.equal(result.status, 200, `${path} returned ${result.status}`)
  return result.body
}

async function waitForEvaluation(evaluationId) {
  const deadline = Date.now() + 180_000
  let evaluation = null
  while (Date.now() < deadline) {
    evaluation = await responseJson(`/evaluations/${evaluationId}`)
    if (evaluation.status === 'completed') return evaluation
    if (evaluation.status === 'failed') throw new Error(`Evaluation ${evaluationId} failed: ${evaluation.failure_reason}`)
    await page.waitForTimeout(300)
  }
  throw new Error(`Timed out waiting for evaluation ${evaluationId}; last status: ${evaluation?.status ?? 'unknown'}`)
}

try {
  await page.goto(baseUrl, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Overview' }).waitFor()
  assert.equal(await page.getByText('VoyageMind · Local product mode').count(), 1)
  const settings = await responseJson('/settings')
  assert.ok(['NZD', 'AUD', 'USD', 'EUR', 'GBP', 'JPY'].includes(settings.default_currency))
  assert.equal(settings.model_provider, 'FIXTURE_MODEL')
  assert.equal(settings.live_model_ready, false)
  assert.equal(settings.model_run_cost_cap_usd, '0')
  assert.equal(settings.model_batch_cost_cap_usd, '0')
  assert.equal(settings.confirmed_billing_usd, null)
  assert.equal(Object.hasOwn(settings, 'api_key'), false)
  await page.screenshot({ path: `${outputDir}/overview-desktop-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1280, height: 800 })
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1), false, 'Laptop Overview should not overflow horizontally')
  await page.screenshot({ path: `${outputDir}/overview-laptop-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1440, height: 900 })

  await page.goto(`${baseUrl}/new-trip`, { waitUntil: 'networkidle' })
  await page.getByLabel('Travel goal').fill('Plan three days from Auckland to Rotorua under NZD 3,000, with no more than four hours of driving per day.')
  await page.getByLabel('Origin').fill('Auckland')
  await page.getByLabel('Destination or region').fill('Rotorua')
  await page.getByLabel('Start date').fill('2027-01-10')
  await page.getByLabel('End date').fill('2027-01-12')
  await page.getByLabel('Travellers').fill('1')
  await page.getByLabel('Currency').selectOption('NZD')
  await page.getByLabel('Total budget').fill('3000')
  await page.getByLabel('Max daily driving (minutes)').fill('240')
  await page.getByLabel('Must visit (comma separated)').fill('Rotorua')
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    window.scrollTo(0, 0)
  })
  await page.waitForTimeout(100)
  await page.screenshot({ path: `${outputDir}/new-trip-desktop-light.png`, fullPage: true })
  await page.getByRole('button', { name: 'Save and start planning' }).click()
  await page.waitForURL(/\/trips\/[0-9a-f-]+\?workspace=1/i)
  const tripId = new URL(page.url()).pathname.split('/').at(-1)
  assert.ok(tripId)
  const initialTrip = await waitForTripStatus(tripId, 'planned')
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
  assert.equal(runDetail.cost_status, 'NOT_REPORTED')
  assert.equal(runDetail.model_calls.length, 0)
  const eventResponse = await page.request.get(`${baseUrl}/api/runs/${firstRun.id}/events?after=0`)
  const persistedEvents = await eventResponse.text()
  assert.match(persistedEvents, /event: tool\.call/)
  assert.match(persistedEvents, /event: validation\.completed/)

  await page.getByRole('heading', { name: 'Daily itinerary' }).waitFor()
  await page.reload({ waitUntil: 'domcontentloaded' })
  await page.getByRole('heading', { name: 'Daily itinerary' }).waitFor()
  await page.getByText('Connected to persisted SSE').waitFor()
  await page.getByRole('heading', { name: 'Accommodation estimates' }).waitFor()
  await page.getByRole('heading', { name: 'Constraint checks' }).waitFor()
  await page.getByRole('heading', { name: 'Sources and assumptions' }).waitFor()
  await page.locator('[aria-label="Offline itinerary map"] canvas.maplibregl-canvas').waitFor({ timeout: 30_000 })
  await page.screenshot({ path: `${outputDir}/trip-workspace-desktop-light.png`, fullPage: true })

  await page.getByLabel('Budget (NZD)').fill('3500')
  await page.getByRole('button', { name: 'Save revision & replan' }).click()
  await page.getByText('New revision saved and planning restarted.').waitFor({ timeout: 20_000 })
  const revisedTrip = await waitForTripStatus(tripId, 'planned', 2)
  await page.getByText('Revision 1').waitFor()
  await page.getByText('Revision 2 · current', { exact: true }).waitFor()
  await page.getByRole('heading', { name: 'Daily itinerary' }).waitFor()
  await page.locator('[aria-label="Offline itinerary map"] canvas.maplibregl-canvas').waitFor({ timeout: 30_000 })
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
  const infeasibleTrip = await waitForTripStatus(infeasibleTripId, 'infeasible')
  await page.getByText('No feasible plan').waitFor()
  assert.equal(infeasibleTrip.status, 'infeasible')
  const infeasibleRuns = await responseJson(`/runs?trip_id=${infeasibleTripId}`)
  assert.equal(infeasibleRuns.items[0].status, 'failed')
  assert.match(infeasibleRuns.items[0].failure_reason, /driving limit/i)
  await page.screenshot({ path: `${outputDir}/trip-infeasible-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/trips`, { waitUntil: 'networkidle' })
  await page.getByLabel('Search trips').waitFor()
  await page.screenshot({ path: `${outputDir}/my-trips-desktop-light.png`, fullPage: true })
  await page.getByLabel('Search trips').fill('Rotorua')
  const listedTrip = page.locator(`a[href="/trips/${tripId}"]:not([data-slot="button"])`)
  await listedTrip.waitFor()
  assert.equal((await listedTrip.textContent())?.trim(), 'Auckland → Rotorua')
  assert.ok((await responseJson(`/trips?search=Rotorua`)).items.some((trip) => trip.id === tripId))

  await page.goto(`${baseUrl}/places`, { waitUntil: 'networkidle' })
  await page.getByLabel('Search places').fill('Christchurch')
  const placeCard = page.locator('article').filter({ has: page.getByRole('heading', { name: 'Christchurch', exact: true }) })
  const savedBeforePreference = await responseJson('/saved-places')
  const existingChristchurch = savedBeforePreference.find((item) => item.place.city === 'Christchurch')
  if (!existingChristchurch) {
    await placeCard.getByRole('button', { name: 'Prefer', exact: true }).click()
    await page.getByText('Place saved.').waitFor({ timeout: 10_000 })
  } else if (existingChristchurch.preference_type !== 'PREFERRED') {
    const response = await page.request.post(`${baseUrl}/api/saved-places`, {
      data: { city: 'Christchurch', tags: existingChristchurch.tags, preference_type: 'PREFERRED' },
    })
    assert.equal(response.status(), 201)
  }
  const savedPlaces = await responseJson('/saved-places')
  assert.ok(savedPlaces.some((item) => item.place.city === 'Christchurch' && item.preference_type === 'PREFERRED'))
  await page.screenshot({ path: `${outputDir}/saved-places-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/memory`, { waitUntil: 'networkidle' })
  await page.getByLabel('Preference key', { exact: true }).selectOption('preferred_destinations')
  await page.getByLabel('Value', { exact: true }).fill('Queenstown, Wānaka')
  await page.getByLabel('Source type').selectOption('CONFIRMED_LONG_TERM_MEMORY')
  await page.getByRole('button', { name: 'Save preference' }).click()
  await page.getByText('Preference saved.').waitFor({ timeout: 10_000 })
  const preferences = await responseJson('/preferences')
  assert.ok(preferences.some((item) => item.key === 'preferred_destinations' && item.active))

  const e2eMemorySource = `e2e-memory-${Date.now()}`
  await page.getByLabel('Memory type').selectOption('SEMANTIC')
  await page.getByLabel('Key', { exact: true }).fill('preferred_transportation')
  await page.getByLabel('Value (JSON or plain text)').fill('public_transit')
  await page.getByLabel('Confidence (0–1)').fill('0.93')
  await page.getByLabel('Provenance').selectOption('USER_CONFIRMED')
  await page.getByLabel('Tags (comma separated)').fill('bus, transit, city')
  await page.getByLabel('Source reference (optional)').fill(e2eMemorySource)
  await page.getByLabel('User confirmed').check()
  await page.getByRole('button', { name: 'Save memory' }).click()
  await page.getByText('Memory record saved.').waitFor({ timeout: 10_000 })
  const memoryArticle = page.locator('article').filter({ hasText: e2eMemorySource }).first()
  await memoryArticle.waitFor({ timeout: 10_000 })

  await page.getByLabel('Current goal').fill('Drive for the current city trip.')
  await page.getByLabel('Current request (JSON)').fill('{"transportation":"driving","budget_total_minor":120000}')
  await page.getByLabel('Memory strategy').selectOption('HYBRID_MEMORY')
  await page.getByLabel('Context strategy').selectOption('STRUCTURED_COMPRESSION')
  await page.getByRole('button', { name: 'Build context preview' }).click()
  await page.getByText('Effective preferences').waitFor({ timeout: 10_000 })
  await page.waitForFunction(() => [...document.querySelectorAll('pre')].some((element) => element.textContent?.includes('preferred_transportation') && element.textContent.includes('driving')))
  const effectivePreferences = await page.locator('pre').last().textContent()
  assert.ok(effectivePreferences?.includes('"preferred_transportation": "driving"'))
  await page.getByText('Preservation checks: all passed').waitFor({ timeout: 10_000 })

  await page.getByRole('button', { name: 'Run offline comparison' }).click()
  await page.getByText(/memory-context-v1 · 8 scenarios/).waitFor({ timeout: 10_000 })
  await page.getByRole('cell', { name: 'SEMANTIC_MEMORY' }).first().waitFor({ timeout: 10_000 })
  await page.addStyleTag({ content: '[data-sonner-toaster] { display: none !important; }' })
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    window.scrollTo(0, 0)
  })
  await page.screenshot({ path: `${outputDir}/memory-desktop-light.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => window.scrollTo(0, 0))
  const hasMemoryOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
  assert.equal(hasMemoryOverflow, false, 'Memory workspace should not overflow horizontally on mobile.')
  await page.screenshot({ path: `${outputDir}/memory-mobile-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1440, height: 900 })

  await page.goto(`${baseUrl}/new-trip`, { waitUntil: 'networkidle' })
  assert.equal(await page.getByLabel('Transportation').inputValue(), 'public_transit')
  await page.goto(`${baseUrl}/memory`, { waitUntil: 'networkidle' })
  const savedMemoryArticle = page.locator('article').filter({ hasText: e2eMemorySource }).first()
  await savedMemoryArticle.getByRole('button', { name: 'Delete' }).click()
  await savedMemoryArticle.waitFor({ state: 'detached', timeout: 10_000 })

  await page.goto(`${baseUrl}/new-trip`, { waitUntil: 'networkidle' })
  await page.getByLabel('Travel goal').fill('Draft a future trip using my confirmed destination preferences.')
  await page.getByRole('button', { name: 'Save as draft' }).click()
  await page.waitForURL(/\/trips\/[0-9a-f-]+$/i, { waitUntil: 'domcontentloaded' })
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
  await page.getByRole('heading', { name: 'Execution', exact: true }).waitFor()
  await page.getByText('Planning slots', { exact: true }).waitFor()
  await page.getByText(firstRun.id.slice(0, 12), { exact: false }).waitFor()
  await page.screenshot({ path: `${outputDir}/agent-activity-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/learning`, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Agent Learning Lab' }).waitFor()
  await page.getByRole('heading', { name: 'Research controls' }).waitFor()
  await page.screenshot({ path: `${outputDir}/learning-desktop-light.png`, fullPage: true })

  await page.goto(`${baseUrl}/evaluation`, { waitUntil: 'networkidle' })
  await page.getByLabel('Strategy').selectOption('LANGGRAPH_FIXTURE_AGENT')
  await page.getByRole('button', { name: 'Run offline evaluation' }).click()
  await page.getByText('Evaluation run started.').waitFor({ timeout: 10_000 })
  const evaluations = await responseJson('/evaluations')
  const evaluationId = evaluations.items[0].id
  const evaluation = await waitForEvaluation(evaluationId)
  assert.equal(evaluation.summary.scenario_count, 30)
  assert.equal(evaluation.results.length, 30)
  assert.ok(evaluation.results.every((result) => result.metrics.task_success))
  await page.reload({ waitUntil: 'networkidle' })
  await page.getByLabel('Strategy').selectOption('LANGGRAPH_FIXTURE_AGENT')
  await page.waitForFunction(() => {
    const latestRun = Array.from(document.querySelectorAll('button')).find((button) => button.textContent?.includes('nz-reference-v1'))
    return latestRun?.textContent?.includes('completed') && latestRun.textContent.includes('30 scored')
  }, undefined, { timeout: 30_000 })
  await page.locator('button').filter({ hasText: 'nz-reference-v1' }).first().click()
  await page.getByText(`${evaluation.dataset_version} · ${evaluation.strategy}`, { exact: true }).waitFor({ timeout: 30_000 })
  await page.getByText(evaluation.results[0].scenario_id, { exact: true }).waitFor({ timeout: 30_000 })
  await page.screenshot({ path: `${outputDir}/evaluation-desktop-light.png`, fullPage: true })

  await page.getByRole('combobox').nth(0).selectOption('planning-research-v1')
  await page.getByLabel('Strategy').selectOption('DETERMINISTIC_OR_TOOLS_BASELINE')
  await page.getByRole('button', { name: 'Run offline evaluation' }).click()
  await page.getByText('Evaluation run started.').waitFor({ timeout: 10_000 })
  const researchRuns = await responseJson('/evaluations')
  const researchEvaluationId = researchRuns.items.find((item) => item.dataset_version === 'planning-research-v1').id
  const researchEvaluation = await waitForEvaluation(researchEvaluationId)
  assert.equal(researchEvaluation.summary.scenario_count, 72)
  assert.equal(researchEvaluation.results.length, 72)
  assert.equal(researchEvaluation.summary.dataset_sha256, '7bb1f57235ce7e307d38e9728b54e3f1c246085c7b125e13a40357cca90d519b')
  if (process.env.VOYAGEMIND_EXPECTED_SOURCE_GIT_SHA) {
    assert.equal(researchEvaluation.summary.source_git_sha, process.env.VOYAGEMIND_EXPECTED_SOURCE_GIT_SHA)
  }
  assert.deepEqual(researchEvaluation.summary.dataset_split_counts, {
    development: 24,
    held_out_test: 24,
    validation: 24,
  })
  assert.equal(researchEvaluation.summary.live_model_validation, 'NOT_TESTED')
  await page.waitForFunction(() => {
    const latestResearchRun = Array.from(document.querySelectorAll('button')).find((button) => button.textContent?.includes('planning-research-v1'))
    return latestResearchRun?.textContent?.includes('completed') && latestResearchRun.textContent.includes('72 scored')
  }, undefined, { timeout: 30_000 })
  await page.getByText(`${researchEvaluation.dataset_version} · ${researchEvaluation.strategy}`, { exact: true }).waitFor({ timeout: 30_000 })
  await page.getByText(researchEvaluation.results[0].scenario_id, { exact: true }).waitFor({ timeout: 30_000 })
  await page.screenshot({ path: `${outputDir}/planning-research-evaluation-desktop-light.png`, fullPage: true })

  await page.getByLabel('Strategy').selectOption('LANGGRAPH_FIXTURE_AGENT')
  await page.getByRole('button', { name: 'Run offline evaluation' }).click()
  await page.getByText('Evaluation run started.').waitFor({ timeout: 10_000 })
  const fixtureResearchRuns = await responseJson('/evaluations')
  const fixtureResearchEvaluationId = fixtureResearchRuns.items.find(
    (item) => item.dataset_version === 'planning-research-v1' && item.strategy === 'LANGGRAPH_FIXTURE_AGENT',
  ).id
  const fixtureResearchEvaluation = await waitForEvaluation(fixtureResearchEvaluationId)
  assert.equal(fixtureResearchEvaluation.summary.scenario_count, 72)
  assert.equal(fixtureResearchEvaluation.results.length, 72)
  assert.equal(fixtureResearchEvaluation.summary.dataset_sha256, researchEvaluation.summary.dataset_sha256)
  assert.equal(fixtureResearchEvaluation.summary.live_model_validation, 'NOT_TESTED')
  assert.equal(fixtureResearchEvaluation.summary.expected_tool_recovery_accuracy, 1)
  assert.equal(fixtureResearchEvaluation.summary.unverified_constraint_preservation_rate, 1)
  assert.equal(fixtureResearchEvaluation.summary.replanning_success_rate, 1)
  await page.waitForFunction(() => {
    const latestResearchRun = Array.from(document.querySelectorAll('button')).find((button) => button.textContent?.includes('planning-research-v1'))
    return latestResearchRun?.textContent?.includes('completed') && latestResearchRun.textContent.includes('72 scored')
  }, undefined, { timeout: 30_000 })
  await page.getByText(`${fixtureResearchEvaluation.dataset_version} · ${fixtureResearchEvaluation.strategy}`, { exact: true }).waitFor({ timeout: 30_000 })
  await page.getByText(fixtureResearchEvaluation.results[0].scenario_id, { exact: true }).waitFor({ timeout: 30_000 })
  await page.screenshot({ path: `${outputDir}/planning-research-fixture-evaluation-desktop-light.png`, fullPage: true })

  const parallelEvaluationPost = page.waitForResponse((response) =>
    response.url().endsWith('/api/evaluations') && response.request().method() === 'POST',
  )
  await page.getByLabel('Strategy').selectOption('MULTI_AGENT_PARALLEL_RESEARCH')
  await page.getByRole('button', { name: 'Run offline evaluation' }).click()
  const parallelEvaluationStart = await parallelEvaluationPost
  assert.equal(parallelEvaluationStart.status(), 202)
  const parallelEvaluationId = (await parallelEvaluationStart.json()).id
  const parallelEvaluation = await waitForEvaluation(parallelEvaluationId)
  assert.equal(parallelEvaluation.strategy, 'MULTI_AGENT_PARALLEL_RESEARCH')
  assert.equal(parallelEvaluation.dataset_version, 'planning-research-v1')
  assert.equal(parallelEvaluation.summary.scenario_count, 72)
  assert.equal(parallelEvaluation.results.length, 72)
  assert.equal(parallelEvaluation.summary.dataset_sha256, researchEvaluation.summary.dataset_sha256)
  assert.equal(parallelEvaluation.summary.total_model_call_count, 0)
  assert.equal(parallelEvaluation.summary.shared_budget_per_scenario.workers_share_one_ledger, true)
  assert.equal(parallelEvaluation.summary.shared_batch_budget.workers_share_one_ledger, true)
  assert.equal(parallelEvaluation.summary.shared_batch_budget.tool_call_count, parallelEvaluation.summary.total_tool_call_count)
  assert.equal(parallelEvaluation.summary.shared_batch_budget.agent_call_count, parallelEvaluation.summary.total_agent_call_count)
  assert.equal(typeof parallelEvaluation.summary.mean_parallel_efficiency, 'number')
  assert.ok(parallelEvaluation.summary.mean_parallel_efficiency >= 0)
  assert.ok(parallelEvaluation.results.every((result) =>
    result.metrics.model_call_count === 0 &&
    result.metrics.primary_tool_call_count <= 8 &&
    result.metrics.replanning_tool_call_count <= 8 &&
    result.metrics.primary_agent_call_count <= 24 &&
    result.metrics.replanning_agent_call_count <= 24,
  ))
  await page.getByText(`${parallelEvaluation.dataset_version} · ${parallelEvaluation.strategy}`, { exact: true }).waitFor({ timeout: 30_000 })
  await page.getByText(parallelEvaluation.results[0].scenario_id, { exact: true }).waitFor({ timeout: 30_000 })
  await page.getByText('mean parallel efficiency', { exact: true }).waitFor({ timeout: 30_000 })
  await page.screenshot({ path: `${outputDir}/planning-research-multi-agent-parallel-desktop-light.png`, fullPage: true })

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(baseUrl, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Overview' }).waitFor()
  await page.screenshot({ path: `${outputDir}/overview-mobile-light.png`, fullPage: true })
  const hasHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
  const overflowCandidates = hasHorizontalOverflow ? await page.evaluate(() => Array.from(document.querySelectorAll('body *')).map((element) => {
    const rect = element.getBoundingClientRect()
    const htmlElement = element
    return {
      tag: element.tagName,
      id: htmlElement.id,
      className: typeof htmlElement.className === 'string' ? htmlElement.className : '',
      text: htmlElement.innerText?.trim().slice(0, 80),
      left: Math.round(rect.left),
      right: Math.round(rect.right),
      width: Math.round(rect.width),
      scrollWidth: htmlElement.scrollWidth,
      clientWidth: htmlElement.clientWidth,
    }
  }).filter((element) => element.right > window.innerWidth + 1 || element.scrollWidth > element.clientWidth + 1).sort((a, b) => b.right - a.right).slice(0, 12)) : []
  assert.equal(hasHorizontalOverflow, false, `Mobile Overview should not overflow horizontally: ${JSON.stringify(overflowCandidates)}`)

  await page.setViewportSize({ width: 1440, height: 900 })
  await page.getByRole('button', { name: 'Switch to research mode' }).click()
  await page.getByText('VoyageMind · Local research mode').waitFor()
  await page.goto(`${baseUrl}/research`, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Research Dashboard' }).waitFor()
  if (expectResearchEvidence) {
    await page.getByRole('heading', { name: 'Policy routers' }).waitFor({ timeout: 20_000 })
    await page.getByRole('heading', { name: 'Experience modes' }).waitFor()
    for (const mode of ['FIXED_STRATEGY', 'RULE_BASED_ROUTER', 'LEARNED_CATEGORY_ROUTER', 'NO_EXPERIENCE', 'EXPERIENCE_RETRIEVAL', 'EXPERIENCE_GUIDED_POLICY']) {
      assert.equal(await page.getByText(mode, { exact: true }).count(), 1, `Expected stored paired replay mode ${mode}.`)
    }
    await page.getByText(/Approved category matches: 26/).waitFor()
  } else {
    await page.getByText('NOT_RUN · no matching frozen TRAIN policy and complete VALIDATION set.').waitFor()
  }
  await page.getByRole('button', { name: 'Run memory/context fixtures' }).click()
  await page.getByText('8 scenarios · 16 combinations').waitFor({ timeout: 15_000 })
  assert.equal(await page.getByText(/model calls 0 · cost N\/A/).count(), 1)
  await page.addStyleTag({ content: '[data-sonner-toaster] { display: none !important; }' })
  await page.screenshot({ path: `${outputDir}/research-dashboard-desktop-light.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  const hasResearchOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
  assert.equal(hasResearchOverflow, false, 'Research Dashboard should not overflow horizontally on mobile.')
  await page.screenshot({ path: `${outputDir}/research-dashboard-mobile-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1440, height: 900 })

  const tripsBeforeTemplate = (await responseJson('/trips')).total
  await page.goto(`${baseUrl}/demos`, { waitUntil: 'networkidle' })
  const demoHeadings = [
    '1 · Basic travel planning',
    '2 · South Island road trip',
    '3 · Infeasible request',
    '4 · Dynamic replanning',
    '5 · Personalized planning',
    '6 · Multi-agent planning',
    '7 · Real-world tools',
    '8 · Agent research comparison',
    '9 · Learned policy',
  ]
  for (const heading of demoHeadings) await page.getByRole('heading', { name: heading, exact: true }).waitFor()
  if (expectResearchEvidence) {
    await page.getByText('EXISTING VALIDATION RESULTS', { exact: true }).waitFor()
    await page.getByText('EXISTING OFFLINE REPLAY', { exact: true }).waitFor()
  } else {
    assert.equal(await page.getByText('NOT_RUN', { exact: true }).count(), 2, 'Research demos should remain NOT_RUN without a matching evidence group and frozen policy.')
  }
  await page.screenshot({ path: `${outputDir}/demonstrations-desktop-light.png`, fullPage: true })
  await page.getByRole('link', { name: 'Open trip template' }).first().click()
  await page.getByText('Demo template loaded.').waitFor()
  assert.equal(new URL(page.url()).searchParams.get('demo'), 'basic')
  assert.equal(await page.getByLabel('Origin').inputValue(), 'Auckland')
  assert.equal(await page.getByLabel('Destination or region').inputValue(), 'Rotorua')
  assert.equal(await page.getByLabel('Currency').inputValue(), 'NZD', 'The basic template keeps its stated NZD budget even when the saved default currency differs.')
  assert.equal((await responseJson('/trips')).total, tripsBeforeTemplate, 'Opening a template must not save a trip.')
  assert.equal(consoleErrors.length, 0, `Browser console errors: ${consoleErrors.join(' | ')}`)
  await page.screenshot({ path: `${outputDir}/demo-template-review-desktop-light.png`, fullPage: true })

  assert.deepEqual(consoleErrors, [], `Browser console errors: ${consoleErrors.join(' | ')}`)
  await writeFile(`${outputDir}/e2e-state.json`, JSON.stringify({ tripId, firstRunId: firstRun.id, infeasibleTripId, evaluationId, researchEvaluationId, fixtureResearchEvaluationId, parallelEvaluationId }, null, 2))
  console.log(JSON.stringify({ status: 'passed', tripId, firstRunId: firstRun.id, infeasibleTripId, evaluationId, researchEvaluationId, fixtureResearchEvaluationId, parallelEvaluationId, screenshotDirectory: outputDir }))
} finally {
  await browser.close()
}
