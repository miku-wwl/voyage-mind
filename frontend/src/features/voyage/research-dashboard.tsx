import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import {
  Activity,
  ArrowRight,
  BrainCircuit,
  FlaskConical,
  ShieldCheck,
} from 'lucide-react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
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
  type EvaluationRun,
  type EvaluationStrategy,
  type LearnedPolicy,
  type MemoryEvaluation,
  type MemoryEvaluationSummary,
} from './api'

const supportedStrategies: Array<{ id: EvaluationStrategy; label: string }> = [
  { id: 'DETERMINISTIC_OR_TOOLS_BASELINE', label: 'Deterministic OR-Tools' },
  { id: 'LANGGRAPH_FIXTURE_AGENT', label: 'LangGraph fixture agent' },
  {
    id: 'MULTI_AGENT_SEQUENTIAL_SPECIALISTS',
    label: 'Multi-agent · Sequential',
  },
  { id: 'MULTI_AGENT_SUPERVISOR_WORKERS', label: 'Multi-agent · Supervisor' },
  { id: 'MULTI_AGENT_PARALLEL_RESEARCH', label: 'Multi-agent · Parallel' },
]

const notRunStrategies = [
  'Direct LLM',
  'ReAct',
  'Plan-and-Execute',
  'Reflection',
  'Hybrid Planning',
]
const EMPTY_RUNS: EvaluationRun[] = []

type RunGroup = {
  datasetVersion: string
  datasetSha: string
  sourceSha: string
  split: string
  runs: Map<string, EvaluationRun>
  latestAt: number
}

type RouterSummary = {
  mode: string
  task_success_rate?: number
  mean_reward?: number
  hard_constraint_violation_count?: number
  mean_tool_calls?: number
}

type LearningComparison = {
  routers?: RouterSummary[]
  results?: RouterSummary[]
  comparison_type?: string
  approved_category_matches?: number
}

type ScenarioResult = NonNullable<EvaluationRun['results']>[number]

function selectedSplit(run: EvaluationRun): string {
  const manifest = run.manifest as
    | { configuration?: { selected_split?: string } }
    | undefined
  return (
    manifest?.configuration?.selected_split ??
    String(run.summary?.selected_split ?? 'N/A')
  )
}

function runGroupKey(run: EvaluationRun): string | null {
  const datasetSha = String(run.summary?.dataset_sha256 ?? '')
  const sourceSha = String(run.summary?.source_git_sha ?? '')
  if (!datasetSha || !sourceSha) return null
  return [run.dataset_version, datasetSha, sourceSha, selectedSplit(run)].join(
    '|'
  )
}

function latestComparableGroup(
  runs: EvaluationRun[],
  split?: string
): RunGroup | null {
  const groups = new Map<string, RunGroup>()
  for (const run of runs) {
    if (run.status !== 'completed' || (split && selectedSplit(run) !== split))
      continue
    const key = runGroupKey(run)
    if (!key) continue
    const datasetSha = String(run.summary?.dataset_sha256 ?? '')
    const sourceSha = String(run.summary?.source_git_sha ?? '')
    const latestAt = Date.parse(run.finished_at ?? run.started_at)
    const group = groups.get(key) ?? {
      datasetVersion: run.dataset_version,
      datasetSha,
      sourceSha,
      split: selectedSplit(run),
      runs: new Map<string, EvaluationRun>(),
      latestAt,
    }
    const previous = group.runs.get(run.strategy)
    if (
      !previous ||
      Date.parse(previous.finished_at ?? previous.started_at) < latestAt
    ) {
      group.runs.set(run.strategy, run)
    }
    group.latestAt = Math.max(group.latestAt, latestAt)
    groups.set(key, group)
  }

  return (
    [...groups.values()]
      .filter((group) =>
        supportedStrategies.every((strategy) => group.runs.has(strategy.id))
      )
      .sort((left, right) => right.latestAt - left.latestAt)[0] ?? null
  )
}

function displayUnavailable(value: unknown): string {
  if (value === null || value === undefined) return 'N/A'
  if (
    typeof value === 'string' &&
    (value.startsWith('NOT_AVAILABLE') || value.startsWith('NOT_APPLICABLE'))
  ) {
    return 'N/A · no model call'
  }
  return String(value)
}

function percent(value: unknown): string {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : 'N/A'
}

function number(value: unknown, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toFixed(digits)
    : 'N/A'
}

function summarizeFailureCategories(value: unknown): Array<[string, number]> {
  if (!value || typeof value !== 'object') return []
  return Object.entries(value as Record<string, unknown>)
    .filter(
      (entry): entry is [string, number] =>
        typeof entry[1] === 'number' && entry[1] > 0
    )
    .sort((left, right) => right[1] - left[1])
}

function Metric({
  label,
  value,
  note,
  icon: Icon,
}: {
  label: string
  value: string | number
  note: string
  icon: typeof Activity
}) {
  return (
    <Card>
      <CardHeader className='flex flex-row items-center justify-between gap-3 pb-2'>
        <CardDescription>{label}</CardDescription>
        <Icon className='size-4 text-muted-foreground' />
      </CardHeader>
      <CardContent>
        <p className='text-2xl font-semibold tracking-tight'>{value}</p>
        <p className='mt-1 text-xs text-muted-foreground'>{note}</p>
      </CardContent>
    </Card>
  )
}

export function ResearchDashboardPage() {
  const runsQuery = useQuery({
    queryKey: ['evaluations'],
    queryFn: api.evaluations,
  })
  const learningQuery = useQuery({
    queryKey: ['learning-summary'],
    queryFn: api.learningSummary,
  })
  const policiesQuery = useQuery({
    queryKey: ['learning-policies'],
    queryFn: api.learningPolicies,
  })
  const runs = runsQuery.data?.items ?? EMPTY_RUNS
  const completedRuns = runs.filter((run) => run.status === 'completed')
  const validationGroup = useMemo(
    () => latestComparableGroup(runs, 'VALIDATION'),
    [runs]
  )
  const allComparableGroup = useMemo(() => latestComparableGroup(runs), [runs])
  const policy = useMemo<LearnedPolicy | undefined>(() => {
    if (!validationGroup) return undefined
    return policiesQuery.data?.items
      .filter(
        (item) =>
          item.status === 'FROZEN' &&
          item.training_split === 'TRAIN' &&
          item.dataset_version === validationGroup.datasetVersion &&
          item.dataset_sha256 === validationGroup.datasetSha &&
          item.source_git_sha === validationGroup.sourceSha
      )
      .sort(
        (left, right) =>
          Date.parse(right.created_at) - Date.parse(left.created_at)
      )[0]
  }, [policiesQuery.data?.items, validationGroup])
  const validationRunIds = useMemo(
    () =>
      validationGroup
        ? supportedStrategies.map(
            (strategy) => validationGroup.runs.get(strategy.id)!.id
          )
        : [],
    [validationGroup]
  )
  const policyId = policy?.id
  const learningComparisonQuery = useQuery({
    queryKey: ['research-learning-comparison', policyId, validationRunIds],
    queryFn: async () => {
      if (!policyId)
        throw new Error(
          'No frozen TRAIN policy matches the latest VALIDATION group.'
        )
      const [routers, experienceModes] = await Promise.all([
        api.evaluateLearningPolicy(policyId, validationRunIds),
        api.compareExperienceModes(validationRunIds),
      ])
      return {
        routers: routers as LearningComparison,
        experienceModes: experienceModes as LearningComparison,
      }
    },
    enabled: Boolean(
      policyId && validationRunIds.length === supportedStrategies.length
    ),
  })
  const [memoryEvaluation, setMemoryEvaluation] =
    useState<MemoryEvaluation | null>(null)
  const memoryMutation = useMutation({
    mutationFn: api.evaluateMemoryContext,
    onSuccess: (result) => {
      setMemoryEvaluation(result)
      toast.success('Synthetic memory and context comparison completed.')
    },
    onError: (error) => toast.error(error.message),
  })
  const sortedRuns = useMemo(
    () =>
      [...runs].sort(
        (left, right) =>
          Date.parse(right.started_at) - Date.parse(left.started_at)
      ),
    [runs]
  )
  const [selectedRunId, setSelectedRunId] = useState('')
  const selectedRunIdResolved = selectedRunId || sortedRuns[0]?.id || ''
  const runDetailQuery = useQuery({
    queryKey: ['evaluation', selectedRunIdResolved],
    queryFn: () => api.evaluation(selectedRunIdResolved),
    enabled: Boolean(selectedRunIdResolved),
  })
  const selectedRun = runDetailQuery.data
  const scorableFailures = (selectedRun?.results ?? []).filter(
    (result) =>
      result.success === false &&
      result.metrics.scorable_offline !== false &&
      !String(result.metrics.research_status ?? '').startsWith('NOT_TESTED')
  )
  const [selectedScenarioId, setSelectedScenarioId] = useState('')
  const selectedScenario =
    selectedRun?.results?.find(
      (result) => result.scenario_id === selectedScenarioId
    ) ??
    selectedRun?.results?.find(
      (result) => !result.success && result.metrics.scorable_offline !== false
    ) ??
    selectedRun?.results?.[0]
  const selectedScenarioIdResolved = selectedScenario?.scenario_id ?? ''
  const currentGroup = validationGroup ?? allComparableGroup
  const learning = learningComparisonQuery.data
  const learningRouters = (learning?.routers.routers ?? []) as RouterSummary[]
  const experienceModes = (learning?.experienceModes.results ??
    []) as RouterSummary[]
  const memorySummaries: MemoryEvaluationSummary[] =
    memoryEvaluation?.summaries ?? []
  const latestDatasetHash = currentGroup?.datasetSha ?? 'N/A'
  const totalModelCalls = completedRuns.reduce(
    (sum, run) =>
      sum +
      (typeof run.summary?.model_call_count === 'number'
        ? run.summary.model_call_count
        : 0),
    0
  )
  const modelCallsDisplay =
    completedRuns.length === 0
      ? 'NOT_RUN'
      : completedRuns.every(
            (run) => typeof run.summary?.model_call_count === 'number'
          )
        ? totalModelCalls
        : 'N/A'

  return (
    <div className='min-h-svh bg-background'>
      <Header fixed>
        <div className='min-w-0'>
          <h1 className='truncate text-lg font-semibold'>Research Dashboard</h1>
          <p className='hidden text-xs text-muted-foreground sm:block'>
            Recorded evidence only · synthetic and live data are labeled
            separately
          </p>
        </div>
        <Button
          asChild
          variant='outline'
          size='sm'
          className='ml-auto shrink-0'
        >
          <Link to='/evaluation'>
            Open Evaluation <ArrowRight />
          </Link>
        </Button>
      </Header>
      <main
        id='main-content'
        className='mx-auto w-full max-w-[1440px] space-y-6 p-4 pb-12 md:p-6 lg:p-8'
      >
        <div className='grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4'>
          <Metric
            label='Recorded runs'
            value={completedRuns.length}
            note='Completed offline evaluations'
            icon={Activity}
          />
          <Metric
            label='Comparable strategies'
            value={currentGroup ? `${currentGroup.runs.size}/5` : 'NOT_RUN'}
            note={
              currentGroup
                ? `${currentGroup.datasetVersion} · ${currentGroup.split}`
                : 'No complete same-hash set'
            }
            icon={FlaskConical}
          />
          <Metric
            label='Recorded model calls'
            value={modelCallsDisplay}
            note='Reported usage only; missing counts stay N/A'
            icon={BrainCircuit}
          />
          <Metric
            label='Held-out data'
            value={learningQuery.data?.held_out_test ?? 'STATUS UNKNOWN'}
            note={
              learningQuery.data?.held_out_test_note ??
              'Dataset exposure status is not available.'
            }
            icon={ShieldCheck}
          />
        </div>

        <section className='grid grid-cols-1 gap-6 xl:grid-cols-2'>
          <Card className='min-w-0'>
            <CardHeader>
              <CardTitle>Strategy comparison</CardTitle>
              <CardDescription>
                {currentGroup
                  ? `Same dataset, hash, source revision, and ${currentGroup.split} split. Scored results come from completed runs.`
                  : 'A comparison stays unavailable until a complete compatible strategy set exists.'}
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-3'>
              {currentGroup && (
                <p className='text-xs break-all text-muted-foreground'>
                  Dataset {currentGroup.datasetVersion} · SHA-256{' '}
                  {currentGroup.datasetSha} · source {currentGroup.sourceSha}
                </p>
              )}
              <div className='overflow-x-auto'>
                <table className='w-full min-w-[680px] text-left text-sm'>
                  <thead>
                    <tr className='border-b text-xs text-muted-foreground'>
                      <th className='p-2'>Strategy</th>
                      <th className='p-2'>Status</th>
                      <th className='p-2'>Scored</th>
                      <th className='p-2'>Success</th>
                      <th className='p-2'>Constraint breaks</th>
                      <th className='p-2'>Mean tools</th>
                    </tr>
                  </thead>
                  <tbody>
                    {supportedStrategies.map((strategy) => {
                      const run = currentGroup?.runs.get(strategy.id)
                      return (
                        <tr
                          key={strategy.id}
                          className='border-b last:border-0'
                        >
                          <td className='p-2 font-medium'>{strategy.label}</td>
                          <td className='p-2'>
                            {run ? (
                              <Badge variant='secondary'>COMPLETED</Badge>
                            ) : (
                              <Badge variant='outline'>NOT_RUN</Badge>
                            )}
                          </td>
                          <td className='p-2'>
                            {run?.summary?.scored_scenario_count ?? 'N/A'}
                          </td>
                          <td className='p-2'>
                            {percent(run?.summary?.task_success_rate)}
                          </td>
                          <td className='p-2'>
                            {typeof run?.summary
                              ?.hard_constraint_violation_rate === 'number'
                              ? percent(
                                  run.summary.hard_constraint_violation_rate
                                )
                              : 'N/A'}
                          </td>
                          <td className='p-2'>
                            {number(run?.summary?.mean_tool_call_count, 3)}
                          </td>
                        </tr>
                      )
                    })}
                    {notRunStrategies.map((strategy) => (
                      <tr key={strategy} className='border-b last:border-0'>
                        <td className='p-2 font-medium'>{strategy}</td>
                        <td className='p-2'>
                          <Badge variant='outline'>NOT_RUN</Badge>
                        </td>
                        <td className='p-2'>N/A</td>
                        <td className='p-2'>N/A</td>
                        <td className='p-2'>N/A</td>
                        <td className='p-2'>N/A</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className='text-xs text-muted-foreground'>
                Model tokens and provider cost: N/A for fixture runs. Local
                evaluator latency is listed in the run ledger below.
              </p>
            </CardContent>
          </Card>

          <Card className='min-w-0'>
            <CardHeader>
              <CardTitle>Memory and context comparison</CardTitle>
              <CardDescription>
                Eight synthetic memory scenarios, four memory strategies, and
                four context strategies. This fixture run makes no model calls
                and is not persisted as a planning evaluation.
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-3'>
              <div className='flex flex-wrap items-center gap-3'>
                <Button
                  onClick={() => memoryMutation.mutate()}
                  disabled={memoryMutation.isPending}
                >
                  {memoryMutation.isPending
                    ? 'Evaluating fixtures…'
                    : 'Run memory/context fixtures'}
                </Button>
                {memoryEvaluation && (
                  <Badge variant='secondary'>
                    8 scenarios · 16 combinations
                  </Badge>
                )}
                {!memoryEvaluation && (
                  <Badge variant='outline'>NOT_RUN in this view</Badge>
                )}
              </div>
              {memoryEvaluation && (
                <>
                  <p className='text-xs break-all text-muted-foreground'>
                    Run {memoryEvaluation.run_id} ·{' '}
                    {memoryEvaluation.dataset_version} · SHA-256{' '}
                    {memoryEvaluation.dataset_sha256} · model calls{' '}
                    {memoryEvaluation.model_call_count} · cost{' '}
                    {displayUnavailable(memoryEvaluation.estimated_cost_usd)}
                  </p>
                  <div className='max-h-[24rem] overflow-auto rounded-md border'>
                    <table className='w-full min-w-[760px] text-left text-xs'>
                      <thead className='sticky top-0 bg-muted'>
                        <tr>
                          <th className='p-2'>Memory</th>
                          <th className='p-2'>Context</th>
                          <th className='p-2'>Success</th>
                          <th className='p-2'>Preference recall</th>
                          <th className='p-2'>Retrieval accuracy</th>
                          <th className='p-2'>Token reduction</th>
                          <th className='p-2'>Local ms</th>
                        </tr>
                      </thead>
                      <tbody>
                        {memorySummaries.map((row) => (
                          <tr
                            key={`${row.memory_strategy}-${row.context_strategy}`}
                            className='border-t'
                          >
                            <td className='p-2'>{row.memory_strategy}</td>
                            <td className='p-2'>{row.context_strategy}</td>
                            <td className='p-2'>
                              {percent(row.task_success_rate)}
                            </td>
                            <td className='p-2'>
                              {percent(row.preference_recall)}
                            </td>
                            <td className='p-2'>
                              {percent(row.retrieval_accuracy)}
                            </td>
                            <td className='p-2'>
                              {percent(row.mean_context_token_reduction_rate)}
                            </td>
                            <td className='p-2'>
                              {number(row.mean_latency_ms, 3)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <p className='text-xs text-muted-foreground'>
                    {memoryEvaluation.retrieval_method}. Token estimates are
                    character-based approximations, not provider tokens;
                    live-model validation is{' '}
                    {memoryEvaluation.live_model_validation}.
                  </p>
                </>
              )}
            </CardContent>
          </Card>
        </section>

        <Card>
          <CardHeader>
            <CardTitle>Learning comparison</CardTitle>
            <CardDescription>
              Replays stored VALIDATION outcomes using a frozen TRAIN policy and
              reviewed synthetic TRAIN experiences. It does not generate a new
              agent trajectory.
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-4'>
            {learningComparisonQuery.isFetching && (
              <p className='text-sm text-muted-foreground'>
                Loading stored policy and validation comparison…
              </p>
            )}
            {learningComparisonQuery.error && (
              <p role='alert' className='text-sm text-destructive'>
                {learningComparisonQuery.error.message}
              </p>
            )}
            {!learningComparisonQuery.isFetching &&
              !learningComparisonQuery.error &&
              !learning && (
                <p className='text-sm text-muted-foreground'>
                  NOT_RUN · no matching frozen TRAIN policy and complete
                  VALIDATION set.
                </p>
              )}
            {learning && (
              <>
                <div className='grid grid-cols-1 gap-4 lg:grid-cols-2'>
                  <RouterTable title='Policy routers' rows={learningRouters} />
                  <RouterTable
                    title='Experience modes'
                    rows={experienceModes}
                  />
                </div>
                <p className='text-xs text-muted-foreground'>
                  Approved category matches:{' '}
                  {learning.experienceModes.approved_category_matches ?? 'N/A'}{' '}
                  · Both reports use offline paired replay; model-weight
                  training is{' '}
                  {learningQuery.data?.model_weight_training ?? 'NOT_EXECUTED'}.
                </p>
              </>
            )}
            <Button asChild variant='outline' size='sm'>
              <Link to='/learning'>
                Open Learning Lab <ArrowRight />
              </Link>
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Recorded experiment details</CardTitle>
            <CardDescription>
              Token usage, provider cost, and local elapsed time are taken from
              each stored manifest/summary. N/A values stay visible when no
              model call occurred.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {runsQuery.isPending ? (
              <p className='text-sm text-muted-foreground'>
                Loading run ledger…
              </p>
            ) : runsQuery.error ? (
              <p role='alert' className='text-sm text-destructive'>
                {runsQuery.error.message}
              </p>
            ) : runs.length === 0 ? (
              <p className='text-sm text-muted-foreground'>
                NOT_RUN · no evaluation records.
              </p>
            ) : (
              <div className='overflow-x-auto'>
                <table className='w-full min-w-[980px] text-left text-xs'>
                  <thead className='bg-muted'>
                    <tr>
                      <th className='p-2'>Run / split</th>
                      <th className='p-2'>Strategy / mode</th>
                      <th className='p-2'>Outcome</th>
                      <th className='p-2'>Tools</th>
                      <th className='p-2'>Tokens</th>
                      <th className='p-2'>Cost</th>
                      <th className='p-2'>Mean / P95 ms</th>
                      <th className='p-2'>Failure</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedRuns.slice(0, 20).map((run) => {
                      const summary = run.summary
                      const failures = summarizeFailureCategories(
                        summary?.failure_categories
                      )
                      return (
                        <tr key={run.id} className='border-t align-top'>
                          <td className='p-2'>
                            <button
                              className='font-medium text-primary underline underline-offset-2'
                              onClick={() => setSelectedRunId(run.id)}
                            >
                              {run.id.slice(0, 8)}
                            </button>
                            <p className='mt-1 text-muted-foreground'>
                              {selectedSplit(run)} ·{' '}
                              {summary?.scored_scenario_count ?? 0}/
                              {summary?.scenario_count ?? 0} scored
                            </p>
                          </td>
                          <td className='p-2'>
                            {run.strategy}
                            <p className='mt-1 text-muted-foreground'>
                              {String(summary?.model_mode ?? 'N/A')} ·{' '}
                              {String(summary?.data_mode ?? 'N/A')}
                            </p>
                          </td>
                          <td className='p-2'>
                            {run.status}
                            <p className='mt-1 text-muted-foreground'>
                              {percent(summary?.task_success_rate)}
                            </p>
                          </td>
                          <td className='p-2'>
                            {number(summary?.mean_tool_call_count, 3)}
                            <p className='mt-1 text-muted-foreground'>
                              model calls{' '}
                              {displayUnavailable(summary?.model_call_count)}
                            </p>
                          </td>
                          <td className='p-2'>
                            {displayUnavailable(summary?.input_tokens)}
                            <p className='mt-1 text-muted-foreground'>
                              out {displayUnavailable(summary?.output_tokens)}
                            </p>
                          </td>
                          <td className='p-2'>
                            {displayUnavailable(summary?.estimated_cost_usd)}
                          </td>
                          <td className='p-2'>
                            {number(summary?.mean_latency_ms, 2)} /{' '}
                            {number(summary?.p95_latency_ms, 2)}
                          </td>
                          <td className='max-w-52 p-2 break-words'>
                            {failures.length
                              ? failures
                                  .map(
                                    ([category, count]) =>
                                      `${category} (${count})`
                                  )
                                  .join(', ')
                              : 'None recorded'}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        <section className='grid grid-cols-1 gap-6 xl:grid-cols-2'>
          <Card className='min-w-0'>
            <CardHeader>
              <CardTitle>Failure analysis</CardTitle>
              <CardDescription>
                Scorable failed scenarios and failure categories from the
                selected stored run. NOT_TESTED rows are excluded.
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-3'>
              <label className='block space-y-1 text-sm font-medium'>
                <span>Recorded run</span>
                <select
                  className='h-10 w-full rounded-md border bg-background px-3 text-sm'
                  value={selectedRunIdResolved}
                  onChange={(event) => setSelectedRunId(event.target.value)}
                  aria-label='Recorded evaluation run'
                >
                  {sortedRuns.map((run) => (
                    <option key={run.id} value={run.id}>
                      {run.id.slice(0, 8)} · {run.strategy} ·{' '}
                      {selectedSplit(run)}
                    </option>
                  ))}
                </select>
              </label>
              {runDetailQuery.isPending && (
                <p className='text-sm text-muted-foreground'>
                  Loading scenario outcomes…
                </p>
              )}
              {selectedRun && (
                <>
                  <p className='text-sm'>
                    Scorable failures:{' '}
                    <strong>{scorableFailures.length}</strong> · NOT_TESTED:{' '}
                    <strong>
                      {selectedRun.summary?.not_tested_scenario_count ?? 'N/A'}
                    </strong>
                  </p>
                  {summarizeFailureCategories(
                    selectedRun.summary?.failure_categories
                  ).length > 0 ? (
                    <ul className='space-y-2'>
                      {summarizeFailureCategories(
                        selectedRun.summary?.failure_categories
                      ).map(([category, count]) => (
                        <li
                          key={category}
                          className='flex justify-between gap-4 rounded-md border p-3 text-sm'
                        >
                          <span className='break-all'>{category}</span>
                          <Badge variant='destructive'>{count}</Badge>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className='rounded-md border p-3 text-sm text-muted-foreground'>
                      No scorable failures were recorded for this run.
                    </p>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          <Card className='min-w-0'>
            <CardHeader>
              <CardTitle>Observable trajectory</CardTitle>
              <CardDescription>
                Scenario, executed tool names, validation checks, outcome, and
                reward. Raw tool arguments and hidden reasoning are not shown.
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-3'>
              {!selectedRun?.results?.length && (
                <p className='text-sm text-muted-foreground'>
                  N/A · this run does not expose scenario trajectories.
                </p>
              )}
              {selectedRun?.results && selectedRun.results.length > 0 && (
                <>
                  <label className='block space-y-1 text-sm font-medium'>
                    <span>Scenario</span>
                    <select
                      className='h-10 w-full rounded-md border bg-background px-3 text-sm'
                      value={selectedScenarioIdResolved}
                      onChange={(event) =>
                        setSelectedScenarioId(event.target.value)
                      }
                      aria-label='Trajectory scenario'
                    >
                      {selectedRun.results.map((result) => (
                        <option key={result.id} value={result.scenario_id}>
                          {result.scenario_id} ·{' '}
                          {result.success
                            ? 'SUCCESS'
                            : String(
                                result.metrics.research_status ?? 'FAILURE'
                              )}
                        </option>
                      ))}
                    </select>
                  </label>
                  {selectedScenario && (
                    <TrajectorySummary result={selectedScenario} />
                  )}
                </>
              )}
            </CardContent>
          </Card>
        </section>
        <div className='flex flex-wrap gap-3 text-sm'>
          <Link
            className='text-primary underline underline-offset-4'
            to='/demos'
          >
            Open demonstration scenarios
          </Link>
          <Link
            className='text-primary underline underline-offset-4'
            to='/tools'
          >
            Open read-only tools
          </Link>
          <span className='break-all text-muted-foreground'>
            Latest comparison dataset SHA-256: {latestDatasetHash}
          </span>
        </div>
      </main>
    </div>
  )
}

function RouterTable({
  title,
  rows,
}: {
  title: string
  rows: RouterSummary[]
}) {
  return (
    <div className='min-w-0 rounded-lg border p-3'>
      <h3 className='mb-3 font-medium'>{title}</h3>
      {rows.length === 0 ? (
        <p className='text-sm text-muted-foreground'>
          NOT_RUN · no compatible paired replay.
        </p>
      ) : (
        <div className='overflow-x-auto'>
          <table className='w-full min-w-[430px] text-left text-xs'>
            <thead>
              <tr className='border-b text-muted-foreground'>
                <th className='p-2'>Mode</th>
                <th className='p-2'>Success</th>
                <th className='p-2'>Reward</th>
                <th className='p-2'>Violations</th>
                <th className='p-2'>Tools</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.mode} className='border-b last:border-0'>
                  <td className='p-2'>{row.mode}</td>
                  <td className='p-2'>{percent(row.task_success_rate)}</td>
                  <td className='p-2'>{number(row.mean_reward, 4)}</td>
                  <td className='p-2'>
                    {row.hard_constraint_violation_count ?? 'N/A'}
                  </td>
                  <td className='p-2'>{number(row.mean_tool_calls, 3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function TrajectorySummary({ result }: { result: ScenarioResult }) {
  const metrics = result.metrics
  const trajectory = (metrics.trajectory ?? {}) as Record<string, unknown>
  const toolCalls = Array.isArray(trajectory.tool_calls)
    ? (trajectory.tool_calls as Array<Record<string, unknown>>)
    : []
  const transitions = Array.isArray(trajectory.state_transitions)
    ? (trajectory.state_transitions as Array<Record<string, unknown>>)
    : []
  const validations = Array.isArray(trajectory.validation)
    ? (trajectory.validation as Array<Record<string, unknown>>)
    : []
  const reward =
    metrics.reward && typeof metrics.reward === 'object'
      ? (metrics.reward as Record<string, unknown>)
      : {}
  const toolNames = toolCalls.map(
    (call) =>
      `${String(call.tool ?? 'tool')} · ${String(call.status ?? 'unknown')}`
  )
  const checks = validations.map(
    (item) =>
      `${String(item.name ?? 'check')}: ${item.passed === true ? 'PASS' : item.passed === false ? 'FAIL' : 'N/A'}`
  )
  return (
    <div className='space-y-3 rounded-lg bg-muted/40 p-3 text-sm'>
      <div className='flex flex-wrap items-center gap-2'>
        <Badge variant={result.success ? 'secondary' : 'destructive'}>
          {result.success ? 'SUCCESS' : 'FAILURE'}
        </Badge>
        <span className='font-medium break-all'>{result.scenario_id}</span>
        <span className='text-muted-foreground'>
          {String(metrics.category ?? 'N/A')} · {number(result.latency_ms, 2)}{' '}
          ms
        </span>
      </div>
      <p>
        Reward: {displayUnavailable(reward.value)} · model calls:{' '}
        {displayUnavailable(metrics.model_call_count)} · local tool calls:{' '}
        {displayUnavailable(metrics.tool_call_count ?? toolNames.length)}
      </p>
      <div>
        <p className='text-xs font-medium text-muted-foreground'>Tools</p>
        <p className='mt-1 break-words'>
          {toolNames.length
            ? toolNames.join(' → ')
            : 'N/A · no tool calls recorded'}
        </p>
      </div>
      <div>
        <p className='text-xs font-medium text-muted-foreground'>Validation</p>
        <p className='mt-1 break-words'>
          {checks.length
            ? checks.join(' · ')
            : 'N/A · no independent checks recorded'}
        </p>
      </div>
      <div>
        <p className='text-xs font-medium text-muted-foreground'>
          Agent state transitions
        </p>
        <p className='mt-1 break-words'>
          {transitions.length
            ? transitions
                .map(
                  (item) =>
                    `${String(item.sequence ?? '?')}. ${String(item.role ?? item.phase ?? 'step')} · ${String(item.status ?? 'unknown')}`
                )
                .join(' · ')
            : 'N/A'}
        </p>
      </div>
      {typeof metrics.failure_category === 'string' && (
        <p className='text-destructive'>
          Failure cause: {metrics.failure_category}
        </p>
      )}
    </div>
  )
}
