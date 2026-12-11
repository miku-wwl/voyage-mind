import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { GitCompareArrows, Play } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Header } from '@/components/layout/header'
import {
  api,
  formatDate,
  type EvaluationConfiguration,
  type EvaluationSplit,
  type EvaluationStrategy,
} from './api'

const splits: Array<{
  value: EvaluationSplit
  label: string
  disabled?: boolean
}> = [
  { value: 'ALL', label: 'ALL · non-held-out splits' },
  { value: 'TRAIN', label: 'TRAIN' },
  { value: 'DEVELOPMENT', label: 'DEVELOPMENT' },
  { value: 'VALIDATION', label: 'VALIDATION' },
  {
    value: 'HELD_OUT_TEST',
    label: 'HELD OUT TEST · locked until candidate freeze',
    disabled: true,
  },
]
const activeEvaluationStatuses = new Set(['queued', 'running'])
const strategies: Array<{ id: EvaluationStrategy; label: string }> = [
  {
    id: 'DETERMINISTIC_OR_TOOLS_BASELINE',
    label: 'Deterministic OR-Tools baseline',
  },
  { id: 'LANGGRAPH_FIXTURE_AGENT', label: 'LangGraph Fixture Agent' },
  {
    id: 'MULTI_AGENT_SEQUENTIAL_SPECIALISTS',
    label: 'Multi-agent · Sequential specialists',
  },
  {
    id: 'MULTI_AGENT_SUPERVISOR_WORKERS',
    label: 'Multi-agent · Supervisor and workers',
  },
  {
    id: 'MULTI_AGENT_PARALLEL_RESEARCH',
    label: 'Multi-agent · Parallel research',
  },
]

function metricLabel(value: string): string {
  return value.replaceAll('_', ' ')
}

function metricValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return 'N/A'
  if (
    typeof value === 'number' &&
    (key.endsWith('_rate') || key.endsWith('_efficiency'))
  ) {
    return (value * 100).toFixed(1) + '%'
  }
  return String(value)
}

export function EvaluationPage() {
  const queryClient = useQueryClient()
  const [strategy, setStrategy] = useState<EvaluationStrategy>(
    'DETERMINISTIC_OR_TOOLS_BASELINE'
  )
  const [datasetVersion, setDatasetVersion] = useState<
    'nz-reference-v1' | 'planning-research-v1' | 'planning-research-v2'
  >('nz-reference-v1')
  const [selectedSplit, setSelectedSplit] = useState<EvaluationSplit>('ALL')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [compareIds, setCompareIds] = useState<string[]>([])
  const [comparison, setComparison] = useState<Awaited<
    ReturnType<typeof api.compareEvaluations>
  > | null>(null)
  const [solverTimeLimit, setSolverTimeLimit] = useState('2')
  const [solverWorkers, setSolverWorkers] = useState('1')
  const [randomSeed, setRandomSeed] = useState('0')
  const [maxSteps, setMaxSteps] = useState('12')
  const [maxToolCalls, setMaxToolCalls] = useState('8')
  const [tokenBudget, setTokenBudget] = useState('0')
  const [costBudget, setCostBudget] = useState('0')

  const runsQuery = useQuery({
    queryKey: ['evaluations'],
    queryFn: api.evaluations,
    refetchInterval: (current) =>
      current.state.data?.items.some((item) =>
        activeEvaluationStatuses.has(item.status)
      )
        ? 1500
        : false,
  })
  const selectedQuery = useQuery({
    queryKey: ['evaluation', selectedId],
    queryFn: () => api.evaluation(selectedId!),
    enabled: Boolean(selectedId),
    refetchInterval: (current) =>
      activeEvaluationStatuses.has(current.state.data?.status ?? '')
        ? 1000
        : false,
  })
  const runMutation = useMutation({
    mutationFn: () => {
      const configuration: EvaluationConfiguration = {
        selected_split: selectedSplit,
        max_steps: Number(maxSteps),
        max_tool_calls: Number(maxToolCalls),
        token_budget: Number(tokenBudget),
        cost_budget_usd: costBudget,
        solver: {
          time_limit_seconds: Number(solverTimeLimit),
          workers: Number(solverWorkers),
          random_seed: Number(randomSeed),
        },
      }
      return api.createEvaluation(strategy, datasetVersion, configuration)
    },
    onSuccess: (result) => {
      setSelectedId(result.id)
      setComparison(null)
      toast.success('Evaluation run started.')
      void queryClient.invalidateQueries({ queryKey: ['evaluations'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const compareMutation = useMutation({
    mutationFn: () => api.compareEvaluations(compareIds),
    onSuccess: (result) => setComparison(result),
    onError: (error) => toast.error(error.message),
  })
  const cancelMutation = useMutation({
    mutationFn: api.cancelEvaluation,
    onSuccess: (run) => {
      void queryClient.invalidateQueries({ queryKey: ['evaluations'] })
      void queryClient.invalidateQueries({ queryKey: ['evaluation', run.id] })
    },
    onError: (error) => toast.error(error.message),
  })

  const runs = runsQuery.data?.items ?? []
  const selected = selectedQuery.data
  const failureCounts = new Map<string, number>()
  for (const result of selected?.results ?? []) {
    const status = String(result.metrics.research_status ?? 'SCORABLE_OFFLINE')
    const scorable =
      result.metrics.scorable_offline !== false &&
      !status.startsWith('NOT_TESTED')
    const category = result.metrics.failure_category
    if (scorable && !result.success && typeof category === 'string') {
      failureCounts.set(category, (failureCounts.get(category) ?? 0) + 1)
    }
  }
  const failureRows = [...failureCounts.entries()].sort(
    (left, right) => right[1] - left[1]
  )
  const maximumFailureCount = Math.max(
    1,
    ...failureRows.map(([, count]) => count)
  )
  useEffect(() => {
    if (selected?.status === 'completed' || selected?.status === 'failed') {
      void queryClient.invalidateQueries({ queryKey: ['evaluations'] })
    }
  }, [queryClient, selected?.status])

  function toggleCompare(id: string) {
    setCompareIds((current) =>
      current.includes(id)
        ? current.filter((item) => item !== id)
        : current.length < 8
          ? [...current, id]
          : current
    )
    setComparison(null)
  }

  const numberField = (
    label: string,
    value: string,
    change: (value: string) => void,
    min: number,
    max: number,
    step = 1
  ) => (
    <label className='space-y-1 text-xs font-medium'>
      <span>{label}</span>
      <input
        className='h-9 w-full rounded-md border border-input bg-background px-2 text-sm'
        type='number'
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(event) => change(event.target.value)}
      />
    </label>
  )

  return (
    <div className='min-h-svh bg-background'>
      <Header fixed>
        <div>
          <h1 className='text-lg font-semibold'>Evaluation Laboratory</h1>
          <p className='hidden text-xs text-muted-foreground sm:block'>
            Versioned offline experiments and paired run comparisons
          </p>
        </div>
      </Header>
      <main
        id='main-content'
        className='mx-auto w-full max-w-[1440px] space-y-6 p-4 pb-12 md:p-6 lg:p-8'
      >
        <Card>
          <CardHeader>
            <CardTitle>Experiment configuration</CardTitle>
            <CardDescription>
              Each run saves its dataset hash, source revision, solver settings,
              runtime limits, and zero-cost offline mode.
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-4'>
            <div className='grid gap-3 sm:grid-cols-2 lg:grid-cols-4'>
              <label className='space-y-1 text-xs font-medium'>
                <span>Dataset</span>
                <select
                  className='h-9 w-full rounded-md border border-input bg-background px-2 text-sm'
                  value={datasetVersion}
                  onChange={(event) => {
                    const version = event.target.value as typeof datasetVersion
                    setDatasetVersion(version)
                    setSelectedSplit(
                      version === 'planning-research-v2' ? 'VALIDATION' : 'ALL'
                    )
                  }}
                >
                  <option value='nz-reference-v1'>
                    NZ reference · 30 frozen scenarios
                  </option>
                  <option value='planning-research-v1'>
                    Planning research v1 · 72 scenarios
                  </option>
                  <option value='planning-research-v2'>
                    Planning research v2 · 136 scenarios
                  </option>
                </select>
              </label>
              <label className='space-y-1 text-xs font-medium'>
                <span>Strategy</span>
                <select
                  className='h-9 w-full rounded-md border border-input bg-background px-2 text-sm'
                  value={strategy}
                  onChange={(event) =>
                    setStrategy(event.target.value as EvaluationStrategy)
                  }
                >
                  {strategies.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className='space-y-1 text-xs font-medium'>
                <span>Dataset split</span>
                <select
                  className='h-9 w-full rounded-md border border-input bg-background px-2 text-sm'
                  value={selectedSplit}
                  onChange={(event) =>
                    setSelectedSplit(event.target.value as EvaluationSplit)
                  }
                >
                  {splits.map((split) => (
                    <option
                      key={split.value}
                      value={split.value}
                      disabled={split.disabled}
                    >
                      {split.label.replaceAll('_', ' ')}
                    </option>
                  ))}
                </select>
              </label>
              <div className='flex items-end'>
                <Button
                  className='w-full'
                  onClick={() => runMutation.mutate()}
                  disabled={runMutation.isPending}
                >
                  <Play />{' '}
                  {runMutation.isPending
                    ? 'Starting…'
                    : 'Run offline evaluation'}
                </Button>
              </div>
            </div>
            <div className='grid gap-3 sm:grid-cols-2 lg:grid-cols-4'>
              {numberField(
                'Solver seconds (0–10)',
                solverTimeLimit,
                setSolverTimeLimit,
                0.01,
                10,
                0.1
              )}
              {numberField(
                'Solver workers (1–4)',
                solverWorkers,
                setSolverWorkers,
                1,
                4
              )}
              {numberField(
                'Random seed',
                randomSeed,
                setRandomSeed,
                0,
                2147483647
              )}
              {numberField('Agent step limit', maxSteps, setMaxSteps, 1, 40)}
              {numberField(
                'Tool call limit',
                maxToolCalls,
                setMaxToolCalls,
                1,
                32
              )}
              {numberField(
                'Token budget (offline, not applied)',
                tokenBudget,
                setTokenBudget,
                0,
                1000000
              )}
              {numberField(
                'Cost budget USD (offline, not applied)',
                costBudget,
                setCostBudget,
                0,
                999999,
                0.01
              )}
              <div className='rounded-md border border-dashed p-2 text-xs text-muted-foreground'>
                FIXTURE_MODEL or deterministic solver · SIMULATED_DATA ·
                memory/context NOT_APPLIED · estimated cost USD 0
              </div>
            </div>
            <div className='rounded-md border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-muted-foreground'>
              Research v2 keeps TRAIN, DEVELOPMENT, VALIDATION, and
              HELD_OUT_TEST separate. ALL includes only TRAIN, DEVELOPMENT, and
              VALIDATION; HELD_OUT_TEST stays locked until a frozen candidate
              can be registered. DSPy uses TRAIN to propose prompts and
              DEVELOPMENT for selection. Adversarial tool-content and stale
              live-data cases remain untested without an LLM or live feed.
            </div>
          </CardContent>
        </Card>

        <div className='grid gap-6 xl:grid-cols-[0.8fr_1.2fr]'>
          <Card>
            <CardHeader>
              <CardTitle>Saved runs</CardTitle>
              <CardDescription>
                PostgreSQL experiment records · select completed runs for a
                paired comparison
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-3'>
              {runsQuery.isPending ? (
                <p className='text-sm text-muted-foreground'>Loading runs…</p>
              ) : runsQuery.error ? (
                <p className='text-sm text-destructive'>
                  {runsQuery.error.message}
                </p>
              ) : runs.length === 0 ? (
                <p className='text-sm text-muted-foreground'>
                  No experiment runs yet.
                </p>
              ) : (
                runs.map((item) => (
                  <div
                    key={item.id}
                    className={
                      'rounded-lg border p-3 ' +
                      (selectedId === item.id ? 'border-primary' : '')
                    }
                  >
                    <div className='flex items-start gap-3'>
                      <input
                        className='mt-1'
                        aria-label={
                          'Select ' +
                          item.dataset_version +
                          ' run for comparison'
                        }
                        type='checkbox'
                        checked={compareIds.includes(item.id)}
                        disabled={
                          item.status !== 'completed' ||
                          (!compareIds.includes(item.id) &&
                            compareIds.length >= 8)
                        }
                        onChange={() => toggleCompare(item.id)}
                      />
                      <button
                        className='min-w-0 flex-1 text-left'
                        onClick={() => setSelectedId(item.id)}
                      >
                        <div className='flex flex-wrap items-center justify-between gap-2'>
                          <span className='font-medium'>
                            {item.dataset_version} ·{' '}
                            {String(
                              item.summary?.selected_split ?? 'legacy split'
                            )}
                          </span>
                          <span className='rounded-full bg-muted px-2 py-1 text-[11px]'>
                            {item.status}
                          </span>
                        </div>
                        <p className='mt-1 text-xs text-muted-foreground'>
                          {item.summary?.scored_scenario_count ??
                            item.summary?.scenario_count ??
                            '—'}{' '}
                          scored ·{' '}
                          {item.summary?.task_success_rate === undefined
                            ? 'pending'
                            : String(
                                Math.round(
                                  Number(item.summary.task_success_rate) * 100
                                )
                              ) + '% task success'}
                        </p>
                        <p className='mt-1 text-xs text-muted-foreground'>
                          {formatDate(item.started_at)} · {item.strategy}
                        </p>
                      </button>
                    </div>
                  </div>
                ))
              )}
              <Button
                variant='outline'
                className='w-full'
                disabled={compareIds.length < 2 || compareMutation.isPending}
                onClick={() => compareMutation.mutate()}
              >
                <GitCompareArrows /> Compare {compareIds.length} selected
              </Button>
            </CardContent>
          </Card>

          <div className='space-y-6'>
            {comparison && (
              <Card>
                <CardHeader>
                  <CardTitle>Paired comparison</CardTitle>
                  <CardDescription>
                    {comparison.dataset_version} ·{' '}
                    {comparison.scored_scenario_count} scorable scenarios ·
                    descriptive only · statistical significance not computed
                  </CardDescription>
                </CardHeader>
                <CardContent className='space-y-3'>
                  {comparison.comparisons_to_first_run.map((item) => (
                    <div
                      key={item.candidate_run_id}
                      className='grid gap-2 rounded-md border p-3 sm:grid-cols-3'
                    >
                      <p className='text-sm font-medium'>
                        {item.baseline_strategy} → {item.candidate_strategy}
                      </p>
                      <p className='text-sm'>
                        Success:{' '}
                        {(item.baseline_task_success_rate * 100).toFixed(1)}% →{' '}
                        {(item.candidate_task_success_rate * 100).toFixed(1)}% (
                        {item.task_success_rate_delta >= 0 ? '+' : ''}
                        {(item.task_success_rate_delta * 100).toFixed(1)} pp)
                      </p>
                      <p className='text-xs text-muted-foreground'>
                        Paired: {item.paired_improvements} improved ·{' '}
                        {item.paired_regressions} regressed · {item.paired_ties}{' '}
                        tied
                      </p>
                    </div>
                  ))}
                </CardContent>
              </Card>
            )}
            <Card>
              <CardHeader>
                <CardTitle>Scenario results</CardTitle>
                <CardDescription>
                  {selected
                    ? selected.dataset_version + ' · ' + selected.strategy
                    : 'Select a run to inspect its outcomes and manifest'}
                </CardDescription>
              </CardHeader>
              <CardContent className='space-y-4'>
                {!selectedId ? (
                  <p className='text-sm text-muted-foreground'>
                    Choose a saved run.
                  </p>
                ) : selectedQuery.isPending ? (
                  <p className='text-sm text-muted-foreground'>
                    Loading scenario results…
                  </p>
                ) : selectedQuery.error ? (
                  <p className='text-sm text-destructive'>
                    {selectedQuery.error.message}
                  </p>
                ) : !selected ? null : activeEvaluationStatuses.has(
                    selected.status
                  ) ? (
                  <div className='flex items-center justify-between gap-3'>
                    <p className='text-sm text-muted-foreground' role='status'>
                      {selected.cancel_requested
                        ? 'Cancellation requested…'
                        : selected.status === 'queued'
                          ? 'Evaluation is queued…'
                          : 'Evaluation is running…'}
                    </p>
                    <Button
                      size='sm'
                      variant='outline'
                      disabled={
                        selected.cancel_requested || cancelMutation.isPending
                      }
                      onClick={() => cancelMutation.mutate(selected.id)}
                    >
                      Cancel evaluation
                    </Button>
                  </div>
                ) : selected.status === 'failed' ? (
                  <p className='text-sm text-destructive' role='status'>
                    {selected.recovery_status === 'interrupted'
                      ? 'Evaluation interrupted. Start a new offline run to retry.'
                      : selected.recovery_status === 'timed_out'
                        ? 'Evaluation timed out. Start a new offline run to retry.'
                        : selected.failure_reason || 'Evaluation failed.'}
                  </p>
                ) : selected.status === 'cancelled' ? (
                  <p className='text-sm text-muted-foreground' role='status'>
                    Evaluation cancelled.
                  </p>
                ) : (
                  <>
                    <div className='flex flex-wrap gap-2'>
                      <a
                        className='rounded-md border px-3 py-2 text-xs hover:bg-accent'
                        href={api.evaluationExportUrl(selected.id, 'json')}
                      >
                        Export JSON
                      </a>
                      <a
                        className='rounded-md border px-3 py-2 text-xs hover:bg-accent'
                        href={api.evaluationExportUrl(selected.id, 'csv')}
                      >
                        Export CSV
                      </a>
                    </div>
                    {selected.summary && (
                      <div className='grid gap-2 sm:grid-cols-2 lg:grid-cols-3'>
                        {Object.entries(selected.summary)
                          .filter(
                            ([key, value]) =>
                              (key.endsWith('_rate') ||
                                [
                                  'scenario_count',
                                  'scored_scenario_count',
                                  'not_tested_scenario_count',
                                  'mean_latency_ms',
                                  'mean_tool_call_count',
                                  'mean_parallel_efficiency',
                                ].includes(key)) &&
                              (typeof value === 'number' || value === null)
                          )
                          .map(([key, value]) => (
                            <div className='rounded-md border p-3' key={key}>
                              <p className='text-xs text-muted-foreground capitalize'>
                                {metricLabel(key)}
                              </p>
                              <p className='mt-1 font-semibold'>
                                {metricValue(key, value)}
                              </p>
                            </div>
                          ))}
                      </div>
                    )}
                    <Card>
                      <CardHeader>
                        <CardTitle>Failure Analysis</CardTitle>
                        <CardDescription>
                          Counts are derived from this run’s scored scenario
                          results. NOT_TESTED cases are excluded.
                        </CardDescription>
                      </CardHeader>
                      <CardContent className='space-y-3'>
                        {failureRows.length === 0 ? (
                          <p className='text-sm text-muted-foreground'>
                            No scored failures in this run.
                          </p>
                        ) : (
                          failureRows.map(([category, count]) => (
                            <div key={category} className='space-y-1'>
                              <div className='flex justify-between gap-3 text-xs'>
                                <span>{metricLabel(category)}</span>
                                <span>{count}</span>
                              </div>
                              <div className='h-2 overflow-hidden rounded-full bg-muted'>
                                <div
                                  className='h-full rounded-full bg-destructive'
                                  style={{
                                    width: `${(count / maximumFailureCount) * 100}%`,
                                  }}
                                />
                              </div>
                            </div>
                          ))
                        )}
                        <p className='text-xs text-muted-foreground'>
                          {selected.summary?.not_tested_scenario_count ?? 0}{' '}
                          scenarios were not tested and are not classified as
                          failures.
                        </p>
                      </CardContent>
                    </Card>
                    <details className='rounded-md border p-3'>
                      <summary className='cursor-pointer text-sm font-medium'>
                        Reproducibility manifest
                      </summary>
                      <pre className='mt-3 max-h-72 overflow-auto text-xs break-all whitespace-pre-wrap text-muted-foreground'>
                        {JSON.stringify(
                          selected.manifest ?? selected.summary,
                          null,
                          2
                        )}
                      </pre>
                    </details>
                    <div className='max-h-[32rem] space-y-2 overflow-auto'>
                      {selected.results?.map((result) => {
                        const status = String(
                          result.metrics.research_status ?? 'SCORABLE_OFFLINE'
                        )
                        const scorable =
                          result.metrics.scorable_offline !== false &&
                          !status.startsWith('NOT_TESTED')
                        const rawTrajectory = result.metrics.trajectory
                        const trajectory =
                          typeof rawTrajectory === 'object' &&
                          rawTrajectory !== null
                            ? (rawTrajectory as Record<string, unknown>)
                            : null
                        const transitionCount = Array.isArray(
                          trajectory?.state_transitions
                        )
                          ? trajectory.state_transitions.length
                          : 0
                        const toolCallCount = Array.isArray(
                          trajectory?.tool_calls
                        )
                          ? trajectory.tool_calls.length
                          : 0
                        return (
                          <article
                            key={result.id}
                            className='rounded-md border p-3'
                          >
                            <div className='flex flex-wrap items-center justify-between gap-2'>
                              <h3 className='text-sm font-medium'>
                                {result.scenario_id}
                              </h3>
                              <span className='text-xs text-muted-foreground'>
                                {!scorable
                                  ? status
                                  : result.success
                                    ? 'Expected result matched'
                                    : 'Expected result not matched'}
                              </span>
                            </div>
                            <p className='mt-1 text-xs text-muted-foreground'>
                              {String(result.metrics.split ?? 'legacy')} ·{' '}
                              {String(result.metrics.category ?? '')} ·{' '}
                              {result.latency_ms} ms
                            </p>
                            {result.failure_details.length > 0 && (
                              <details className='mt-2 text-xs'>
                                <summary className='cursor-pointer'>
                                  Details ({result.failure_details.length})
                                </summary>
                                <ul className='mt-1 list-disc space-y-1 pl-5 text-muted-foreground'>
                                  {result.failure_details.map(
                                    (detail, index) => (
                                      <li key={index}>{detail}</li>
                                    )
                                  )}
                                </ul>
                              </details>
                            )}
                            {trajectory && (
                              <details className='mt-2 rounded-md border p-2 text-xs'>
                                <summary className='cursor-pointer'>
                                  Observable trajectory · {transitionCount}{' '}
                                  state transitions · {toolCallCount} tool calls
                                </summary>
                                <pre className='mt-2 max-h-80 overflow-auto break-all whitespace-pre-wrap text-muted-foreground'>
                                  {JSON.stringify(trajectory, null, 2)}
                                </pre>
                              </details>
                            )}
                          </article>
                        )
                      })}
                    </div>
                  </>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      </main>
    </div>
  )
}
