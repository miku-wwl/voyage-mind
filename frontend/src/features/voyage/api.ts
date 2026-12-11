export type TripRequest = {
  goal: string
  origin: string | null
  destination: string | null
  start_date: string | null
  end_date: string | null
  travellers: number
  currency: string
  budget_total_minor: number | null
  transportation: 'driving' | 'public_transit' | 'flight' | 'mixed'
  planning_strategy:
    | 'SINGLE_AGENT_LANGGRAPH'
    | 'MULTI_AGENT_SEQUENTIAL_SPECIALISTS'
    | 'MULTI_AGENT_SUPERVISOR_WORKERS'
    | 'MULTI_AGENT_PARALLEL_RESEARCH'
  include_live_observations: boolean
  reflection_rounds: 0 | 1 | 2
  travel_style: string
  accommodation_preference: string
  max_daily_driving_minutes: number | null
  max_walking_distance_km: number | null
  must_visit: string[]
  excluded_places: string[]
  additional_requirements: string
  confirmed_preferences: string[]
  inferred_assumptions: string[]
}

export type Trip = {
  id: string
  title: string
  status: string
  archived: boolean
  current_revision: number
  request: TripRequest
  itinerary: Itinerary | null
  created_at: string
  updated_at: string
}

export type SourceReference = {
  uri: string
  title: string
  license: string
  retrieved_at: string
}

export type ConstraintCheck = {
  name: string
  passed: boolean
  detail: string
}

export type ConstraintAssessment = {
  name: string
  status: 'SATISFIED' | 'VIOLATED' | 'UNVERIFIED' | 'NOT_APPLICABLE'
  hard: boolean | null
  detail: string
  evidence: string[]
}

export type SolverStatus =
  | 'SOLVER_OPTIMAL'
  | 'SOLVER_FEASIBLE'
  | 'INFEASIBLE'
  | 'UNKNOWN'
  | 'TIMEOUT'
  | 'INSUFFICIENT_DATA'
export type ModelFeasibilityStatus =
  | 'MODEL_FEASIBLE'
  | 'MODEL_INFEASIBLE'
  | 'INSUFFICIENT_DATA'
  | 'NOT_EVALUATED'
export type RealWorldFeasibilityStatus =
  | 'REAL_WORLD_FEASIBILITY_VERIFIED'
  | 'REAL_WORLD_FEASIBILITY_UNVERIFIED'
  | 'INSUFFICIENT_DATA'
  | 'NOT_ASSESSED'

export type DailyItinerary = {
  day: number
  date: string | null
  city: string
  accommodation: {
    name: string
    city: string
    nightly_cost_minor: number
    nights: number
    estimated_total_minor: number
    data_mode: string
    source: SourceReference
  } | null
  travel_minutes: number
  driving_minutes: number
  driving_distance_m: number
  route_availability_status?:
    | 'CONFIRMED'
    | 'UNVERIFIED'
    | 'UNAVAILABLE'
    | 'NOT_APPLICABLE'
  route_data_mode?:
    | 'SIMULATED_DATA'
    | 'STATIC_REFERENCE_DATA'
    | 'LIVE_READ_ONLY_DATA'
  route_source?: SourceReference | null
  weather_risk_status?: 'HIGH' | 'LOW' | 'UNKNOWN'
  precipitation_probability_percent?: number | null
  weather_timezone?: string | null
  estimated_budget_minor: number
  activities: Array<{
    title: string
    description: string
    place_id: string
    start_time: string
    duration_minutes: number
    estimated_cost_minor: number
    data_mode: string
  }>
}

export type Itinerary = {
  summary: string
  days: DailyItinerary[]
  total_budget_minor: number
  currency: string
  constraint_checks: ConstraintCheck[]
  constraint_assessments?: ConstraintAssessment[]
  solver_outcome?:
    | 'OPTIMAL'
    | 'FEASIBLE'
    | 'INFEASIBLE'
    | 'UNKNOWN'
    | 'TIMEOUT'
    | 'INSUFFICIENT_DATA'
    | null
  solver_status?: SolverStatus | null
  model_feasibility_status?: ModelFeasibilityStatus | null
  real_world_feasibility_status?: RealWorldFeasibilityStatus | null
  assumptions: string[]
  limitations: string[]
  sources: SourceReference[]
  external_observations?: LivePlanningObservation[]
  geojson: {
    type: 'FeatureCollection'
    features: Array<{
      type: 'Feature'
      properties?: Record<string, unknown>
      geometry: { type: string; coordinates: unknown }
    }>
  }
  data_mode: string
}

export type AgentEvent = {
  id: number
  type: string
  node: string
  message: string
  created_at: string
  data: Record<string, unknown>
}

export type RecoveryStatus =
  | 'requeued'
  | 'interrupted'
  | 'timed_out'
  | 'cancelled_without_checkpoint'
  | null

type RuntimeMetrics = {
  worker: {
    state: string
    planning_active: number
    planning_slots: number
    evaluation_active: number
    evaluation_slots: number
  }
  planning: {
    queued: number
    oldest_queued_seconds: number | null
    timed_out: number
    interrupted: number
  }
  evaluation: { queued: number }
  usage: { unknown_attempts: number }
}

export type AgentRun = {
  execution_managed?: boolean
  execution_started?: boolean
  execution_attempt?: number
  recovery_status?: RecoveryStatus
  execution_failure_kind?: string | null
  cancel_requested?: boolean
  can_resume?: boolean
  id: string
  trip_id: string
  trip_revision: number
  strategy: string
  model_provider: string
  model_name: string
  status: string
  tool_call_count: number
  latency_ms: number | null
  input_tokens: number | null
  output_tokens: number | null
  estimated_cost_usd: number | null
  model_budget_cap_usd: number
  reserved_cost_usd: number
  unknown_cost_usd: number
  budget_batch_id: string
  budget_cap_exceeded: boolean
  cost_status: string
  validation: ConstraintCheck[]
  final_result: {
    itinerary?: Itinerary
    missing_information?: string[]
    assumptions?: string[]
    candidate_cities?: string[]
    candidate_history?: Array<{
      candidate_index: number
      candidate_city_ids: string[]
      itinerary: Itinerary
      validation_results: Array<{
        name: string
        passed: boolean
        detail: string
      }>
      valid: boolean
    }>
    reflection_history?: Array<{
      round: number
      status: string
      failed_checks: Array<{ name: string | null; detail: string }>
      candidate_city_ids_before: string[]
      candidate_city_ids_after: string[]
      error_type?: string
    }>
    worker_results?: Array<{
      role: string
      status: string
      candidate_cities?: string[]
      attempt_count?: number
      error?: string | null
      evidence?: Array<Record<string, unknown>>
    }>
    worker_assembly?: { worker_roles?: string[]; source_count?: number }
    agent_call_count?: number
    supervisor_turn_count?: number
  } | null
  failure_reason: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  fixture_mode: boolean
  tool_calls?: Array<{
    name: string
    arguments: Record<string, unknown>
    output_summary: string
    status: string
    duration_ms: number
    data_mode: string
    source: SourceReference
    created_at: string
  }>
  model_calls?: Array<{
    id: string
    kind: string
    provider: string
    model_name: string
    pricing_version: string
    status: string
    input_token_estimate: number
    output_token_limit: number
    input_tokens: number | null
    output_tokens: number | null
    reserved_cost_usd: number
    estimated_cost_usd: number | null
    failure_type: string | null
    created_at: string
    completed_at: string | null
  }>
  events?: AgentEvent[]
}

export type Place = {
  id: string
  name: string
  city: string
  category: string
  latitude: number
  longitude: number
  data_mode: string
  source: SourceReference
  tags: string[]
}

export type SavedPlace = {
  id: string
  place_id: string
  place: Place
  tags: string[]
  preference_type: 'SAVED_ONLY' | 'PREFERRED' | 'EXCLUDED'
  created_at: string
}

export type Preference = {
  id: string
  key: string
  value: unknown
  source_type: string
  active: boolean
  created_at: string
  updated_at: string
}

export type LayeredMemory = {
  id: string
  memory_type: 'EPISODIC' | 'SEMANTIC' | 'PROCEDURAL'
  key: string
  value: unknown
  confidence: number
  provenance:
    | 'USER_EXPLICIT'
    | 'USER_CONFIRMED'
    | 'AGENT_INFERRED'
    | 'SYSTEM_OBSERVED'
    | 'USER_FEEDBACK'
    | 'IMPORT'
  user_confirmed: boolean
  enabled: boolean
  source_ref: string | null
  tags: string[]
  expires_at: string | null
  created_at: string
  updated_at: string
}

export type MemoryEvaluationSummary = {
  memory_strategy: string
  context_strategy: string
  scenario_count: number
  task_success_rate: number
  preference_recall: number
  preference_satisfaction_rate: number | null
  retrieval_accuracy: number
  irrelevant_memory_rate: number
  stale_memory_rate: number
  stale_memory_exclusion_rate: number
  constraint_preservation_rate: number
  mean_context_token_reduction_rate: number
  mean_context_tokens_char_over_4: number
  mean_latency_ms: number
  model_call_count: number
  estimated_cost_usd: string
  live_model_validation: string
}

export type MemoryEvaluation = {
  run_id: string
  dataset_version: string
  dataset_sha256: string
  dataset_scenario_count: number
  retrieval_method: string
  token_estimator: string
  model_call_count: number
  estimated_cost_usd: string
  live_model_validation: string
  summaries: MemoryEvaluationSummary[]
  results: Array<Record<string, unknown>>
}

type ContextPreview = {
  context_strategy: string
  memory_strategy: string
  context: Record<string, unknown>
  effective_preferences: Record<string, unknown>
  memory_conflicts: Array<Record<string, unknown>>
  preservation: Record<string, boolean>
  estimated_tokens_char_over_4: number
  token_budget: number
  cost_status: string
  embedding_method: string
}

export type EvaluationStrategy =
  | 'DETERMINISTIC_OR_TOOLS_BASELINE'
  | 'LANGGRAPH_FIXTURE_AGENT'
  | 'MULTI_AGENT_SEQUENTIAL_SPECIALISTS'
  | 'MULTI_AGENT_SUPERVISOR_WORKERS'
  | 'MULTI_AGENT_PARALLEL_RESEARCH'

export type EvaluationSplit =
  | 'ALL'
  | 'TRAIN'
  | 'DEVELOPMENT'
  | 'VALIDATION'
  | 'HELD_OUT_TEST'

export type EvaluationConfiguration = {
  selected_split: EvaluationSplit
  max_steps: number
  max_tool_calls: number
  token_budget: number
  cost_budget_usd: string
  solver: {
    time_limit_seconds: number
    workers: number
    random_seed: number
  }
}

export type EvaluationRun = {
  execution_attempt?: number
  recovery_status?: RecoveryStatus
  execution_failure_kind?: string | null
  cancel_requested?: boolean
  id: string
  dataset_version: string
  strategy: string
  status: string
  summary: {
    scenario_count?: number
    scored_scenario_count?: number
    not_tested_scenario_count?: number
    task_success_rate?: number
    hard_constraint_satisfaction_rate?: number
    budget_compliance_rate?: number
    time_feasibility_rate?: number
    route_feasibility_rate?: number
    preference_satisfaction_rate?: number
    normal_task_success_rate?: number
    infeasible_detection_rate?: number
    mean_tool_call_count?: number
    mean_latency_ms?: number
    category_success_rates?: Record<string, number>
    dataset_sha256?: string
    [key: string]: unknown
  } | null
  manifest?: Record<string, unknown>
  failure_reason: string | null
  started_at: string
  finished_at: string | null
  results?: Array<{
    id: string
    scenario_id: string
    success: boolean
    metrics: Record<string, unknown>
    failure_details: string[]
    latency_ms: number
  }>
}

type EvaluationComparison = {
  dataset_version: string
  dataset_sha256: string
  comparison_type: string
  statistical_significance: string
  scenario_count: number
  scored_scenario_count: number
  comparisons_to_first_run: Array<{
    baseline_run_id: string
    candidate_run_id: string
    baseline_strategy: string
    candidate_strategy: string
    scenario_count: number
    total_scenario_count: number
    scored_scenario_count: number
    baseline_task_success_rate: number
    candidate_task_success_rate: number
    task_success_rate_delta: number
    paired_improvements: number
    paired_regressions: number
    paired_ties: number
  }>
}

type LearningSummary = {
  stage: string
  reward_version: string
  reward_weights: Record<string, number>
  experience_modes: string[]
  policy_algorithm: string
  training_split: string
  evaluation_split: string
  held_out_test: string
  held_out_test_note: string
  model_weight_training: string
  live_model_calls: number
  source_git_sha: string
}

type LearningExperience = {
  id: string
  experience_type: string
  dataset_version: string
  dataset_sha256: string
  scenario_id: string
  split: string
  task_category: string
  strategy: string
  outcome: string
  reward_value: number | null
  failure_category: string | null
  tool_sequence: Array<{ tool: string; status: string }>
  provenance: Record<string, unknown>
  review_status: 'PENDING' | 'APPROVED' | 'REJECTED'
  origin: string
  created_at: string
  reviewed_at: string | null
}

export type LearnedPolicy = {
  id: string
  dataset_version: string
  dataset_sha256: string
  algorithm: string
  status: string
  training_split: string
  training_run_ids: string[]
  source_git_sha: string
  policy: Record<string, unknown>
  created_at: string
}

type Settings = {
  model_mode: string
  agent_mode: string
  model_provider: string
  model_name: string
  live_model_ready: boolean
  live_model_blockers: string[]
  data_mode: string
  max_steps: number
  max_tool_calls: number
  timeout_seconds: number
  max_output_tokens: number
  default_currency: string
  model_run_cost_cap_usd: string
  model_batch_cost_cap_usd: string
  model_batch_id: string
  model_batch_estimated_cost_usd: string
  model_batch_reserved_cost_usd: string
  model_batch_unknown_cost_usd: string
  model_pricing_version: string | null
  model_pricing_configured: boolean
  confirmed_billing_usd: string | null
}

type ProviderCatalog = {
  model_mode: string
  data_mode: string
  live_provider_calls_enabled: boolean
  notice: string
  providers: Array<{
    id: string
    capabilities: string[]
    mode: string
    enabled: boolean
    endpoint: string
    terms_url: string
    license: string
    commercial_use: string
    rate_limit: string
    cache_ttl_seconds: number
  }>
}

export type ProviderObservation = {
  provider: string
  capability: string
  availability: 'AVAILABLE' | 'UNAVAILABLE' | 'DISABLED'
  data_mode: string
  requested_at: string
  retrieved_at: string | null
  request_parameters: Record<string, unknown>
  coordinates: Record<string, number> | null
  units: Record<string, string>
  source_uri: string
  source_title: string
  license: string
  attribution: string
  cache_ttl_seconds: number
  cache_hit: boolean
  cache_age_seconds: number | null
  freshness: string
  forecast_window: { start: string; end: string } | null
  data: unknown
  error: { code: string; message: string; retryable: boolean } | null
  limitations: string[]
}

export type LivePlanningObservation = {
  purpose: 'route' | 'weather'
  subject: Record<string, string>
  status: 'succeeded' | 'unavailable' | 'disabled' | 'skipped'
  observation: ProviderObservation | null
  note: string | null
  solver_effect: 'ADVISORY_ONLY' | 'SOLVER_INPUT'
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: {
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...init?.headers,
    },
  })
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as {
      detail?: string
    } | null
    throw new Error(payload?.detail ?? `Request failed with ${response.status}`)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

const json = (body: unknown): string => JSON.stringify(body)

export const api = {
  overview: () =>
    request<{
      active_trips: number
      completed_trips: number
      saved_places: number
      planning_success_rate: number | null
      recent_agent_runs: AgentRun[]
      recent_evaluations: EvaluationRun[]
      model_provider: string
      data_mode: string
    }>('/overview'),
  trips: (params = '') =>
    request<{ items: Trip[]; total: number }>(`/trips${params}`),
  trip: (id: string) => request<Trip>(`/trips/${id}`),
  createTrip: (body: Partial<TripRequest>) =>
    request<Trip>('/trips', { method: 'POST', body: json(body) }),
  updateTrip: (id: string, body: Partial<TripRequest>) =>
    request<Trip>(`/trips/${id}`, { method: 'PATCH', body: json(body) }),
  planTrip: (id: string) =>
    request<AgentRun>(`/trips/${id}/plan`, { method: 'POST' }),
  replanTrip: (id: string, body: Partial<TripRequest> = {}) =>
    request<AgentRun>(`/trips/${id}/replan`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: json(body),
    }),
  revisions: (id: string) =>
    request<
      Array<{
        id: string
        revision_number: number
        request: TripRequest
        itinerary: Itinerary | null
        reason: string
      }>
    >(`/trips/${id}/revisions`),
  archiveTrip: (id: string, archived = true) =>
    request<Trip>(`/trips/${id}/archive?archived=${archived}`, {
      method: 'POST',
    }),
  deleteTrip: (id: string) =>
    request<void>(`/trips/${id}`, { method: 'DELETE' }),
  runs: (params = '') => request<{ items: AgentRun[] }>(`/runs${params}`),
  run: (id: string) => request<AgentRun>(`/runs/${id}`),
  cancelRun: (id: string) =>
    request<AgentRun>(`/runs/${id}/cancel`, { method: 'POST' }),
  resumeRun: (id: string) =>
    request<AgentRun>(`/runs/${id}/resume`, { method: 'POST' }),
  places: (query = '') => request<Place[]>(`/places${query}`),
  savedPlaces: (query = '') => request<SavedPlace[]>(`/saved-places${query}`),
  savePlace: (body: {
    city: string
    tags: string[]
    preference_type: string
  }) =>
    request<SavedPlace>('/saved-places', { method: 'POST', body: json(body) }),
  deleteSavedPlace: (id: string) =>
    request<void>(`/saved-places/${id}`, { method: 'DELETE' }),
  preferences: () => request<Preference[]>('/preferences'),
  savePreference: (body: {
    key: string
    value: unknown
    source_type: string
    active: boolean
  }) =>
    request<Preference>('/preferences', { method: 'PUT', body: json(body) }),
  deletePreference: (id: string) =>
    request<void>(`/preferences/${id}`, { method: 'DELETE' }),
  memoryEntries: () => request<LayeredMemory[]>('/memory/entries'),
  createMemoryEntry: (
    body: Omit<LayeredMemory, 'id' | 'created_at' | 'updated_at'>
  ) =>
    request<LayeredMemory>('/memory/entries', {
      method: 'POST',
      body: json(body),
    }),
  updateMemoryEntry: (
    id: string,
    body: Partial<Omit<LayeredMemory, 'id' | 'created_at' | 'updated_at'>>
  ) =>
    request<LayeredMemory>(`/memory/entries/${id}`, {
      method: 'PATCH',
      body: json(body),
    }),
  deleteMemoryEntry: (id: string) =>
    request<void>(`/memory/entries/${id}`, { method: 'DELETE' }),
  previewMemoryContext: (body: Record<string, unknown>) =>
    request<ContextPreview>('/memory/context-preview', {
      method: 'POST',
      body: json(body),
    }),
  evaluateMemoryContext: () =>
    request<MemoryEvaluation>('/memory/evaluate', { method: 'POST' }),
  settings: () => request<Settings>('/settings'),
  runtimeMetrics: () => request<RuntimeMetrics>('/observability/runtime'),
  providers: () => request<ProviderCatalog>('/providers'),
  geocode: (query: string) =>
    request<ProviderObservation>('/providers/geocode', {
      method: 'POST',
      body: json({ query, max_results: 5 }),
    }),
  routeLookup: (body: {
    origin_latitude: number
    origin_longitude: number
    destination_latitude: number
    destination_longitude: number
  }) =>
    request<ProviderObservation>('/providers/route', {
      method: 'POST',
      body: json(body),
    }),
  weatherLookup: (body: {
    latitude: number
    longitude: number
    forecast_days: number
  }) =>
    request<ProviderObservation>('/providers/weather', {
      method: 'POST',
      body: json(body),
    }),
  updateSettings: (body: { default_currency: string }) =>
    request<Preference>('/settings', { method: 'PUT', body: json(body) }),
  evaluations: () => request<{ items: EvaluationRun[] }>('/evaluations'),
  createEvaluation: (
    strategy: EvaluationStrategy,
    datasetVersion:
      | 'nz-reference-v1'
      | 'planning-research-v1'
      | 'planning-research-v2' = 'nz-reference-v1',
    configuration?: Partial<EvaluationConfiguration>
  ) =>
    request<EvaluationRun>('/evaluations', {
      method: 'POST',
      body: json({
        dataset_version: datasetVersion,
        strategy,
        configuration: {
          selected_split: 'ALL',
          max_steps: 12,
          max_tool_calls: 8,
          token_budget: 0,
          cost_budget_usd: '0',
          solver: { time_limit_seconds: 2, workers: 1, random_seed: 0 },
          ...configuration,
        },
      }),
    }),
  evaluation: (id: string) => request<EvaluationRun>(`/evaluations/${id}`),
  cancelEvaluation: (id: string) =>
    request<EvaluationRun>(`/evaluations/${id}/cancel`, { method: 'POST' }),
  compareEvaluations: (runIds: string[]) =>
    request<EvaluationComparison>('/evaluations/compare', {
      method: 'POST',
      body: json({ run_ids: runIds }),
    }),
  evaluationExportUrl: (id: string, format: 'json' | 'csv') =>
    `/api/evaluations/${id}/export.${format}`,
  learningSummary: () => request<LearningSummary>('/learning'),
  learningExperiences: () =>
    request<{ items: LearningExperience[]; limit: number }>(
      '/learning/experiences'
    ),
  importLearningExperiences: (runId: string) =>
    request<Record<string, unknown>>(`/learning/experiences/import/${runId}`, {
      method: 'POST',
    }),
  reviewLearningExperience: (
    id: string,
    reviewStatus: 'APPROVED' | 'REJECTED'
  ) =>
    request<LearningExperience>(`/learning/experiences/${id}/review`, {
      method: 'PATCH',
      body: json({ review_status: reviewStatus }),
    }),
  trainLearningPolicy: (runIds: string[]) =>
    request<LearnedPolicy>('/learning/policies/train', {
      method: 'POST',
      body: json({ run_ids: runIds }),
    }),
  learningPolicies: () =>
    request<{ items: LearnedPolicy[]; limit: number }>('/learning/policies'),
  evaluateLearningPolicy: (policyId: string, runIds: string[]) =>
    request<Record<string, unknown>>(
      `/learning/policies/${policyId}/evaluate`,
      {
        method: 'POST',
        body: json({ run_ids: runIds }),
      }
    ),
  compareExperienceModes: (runIds: string[]) =>
    request<Record<string, unknown>>('/learning/experiences/compare', {
      method: 'POST',
      body: json({ run_ids: runIds }),
    }),
}

export function money(minor: number, currency = 'NZD'): string {
  return new Intl.NumberFormat(undefined, {
    style: 'currency',
    currency,
  }).format(minor / 100)
}

export function formatDate(value: string | null): string {
  return value
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
        new Date(value)
      )
    : '—'
}
