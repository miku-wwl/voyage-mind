import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { BrainCircuit, Check, Download, GraduationCap, X } from 'lucide-react'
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
import { api, type EvaluationRun, type LearnedPolicy } from './api'

const strategies = [
  'DETERMINISTIC_OR_TOOLS_BASELINE',
  'LANGGRAPH_FIXTURE_AGENT',
  'MULTI_AGENT_SEQUENTIAL_SPECIALISTS',
  'MULTI_AGENT_SUPERVISOR_WORKERS',
  'MULTI_AGENT_PARALLEL_RESEARCH',
]

function runSplit(run: EvaluationRun): string | undefined {
  const manifest = run.manifest as
    | { configuration?: { selected_split?: string } }
    | undefined
  return manifest?.configuration?.selected_split
}

function hasCompleteStrategySet(ids: string[], runs: EvaluationRun[]): boolean {
  const selectedStrategies = new Set(
    ids
      .map((id) => runs.find((run) => run.id === id)?.strategy)
      .filter((value): value is string => Boolean(value))
  )
  return (
    ids.length === strategies.length &&
    strategies.every((strategy) => selectedStrategies.has(strategy))
  )
}

function RunSelector({
  title,
  split,
  runs,
  selected,
  onChange,
}: {
  title: string
  split: 'TRAIN' | 'VALIDATION'
  runs: EvaluationRun[]
  selected: string[]
  onChange: (next: string[]) => void
}) {
  const choices = runs.filter(
    (run) =>
      run.dataset_version === 'planning-research-v2' && runSplit(run) === split
  )
  const toggle = (id: string) =>
    onChange(
      selected.includes(id)
        ? selected.filter((item) => item !== id)
        : [...selected, id]
    )
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>
          Choose one completed run per strategy from the same dataset, source
          revision, and split.
        </CardDescription>
      </CardHeader>
      <CardContent className='space-y-2'>
        {choices.length === 0 ? (
          <p className='text-sm text-muted-foreground'>
            No {split} runs yet. Start five v2 offline runs on the Evaluation
            page.
          </p>
        ) : (
          choices.map((run) => (
            <label
              key={run.id}
              className='flex cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm hover:bg-muted/50'
            >
              <input
                type='checkbox'
                checked={selected.includes(run.id)}
                disabled={run.status !== 'completed'}
                onChange={() => toggle(run.id)}
                className='mt-1 size-4 accent-primary'
              />
              <span className='min-w-0 flex-1'>
                <span className='block font-medium break-all'>
                  {run.strategy}
                </span>
                <span className='text-xs text-muted-foreground'>
                  {run.status} · {run.id.slice(0, 8)} ·{' '}
                  {run.summary?.scored_scenario_count ?? '—'} scored
                </span>
              </span>
              <span className='text-xs text-muted-foreground'>
                {run.summary?.dataset_sha256
                  ? String(run.summary.dataset_sha256).slice(0, 8)
                  : 'hash pending'}
              </span>
            </label>
          ))
        )}
        {selected.length > 0 && (
          <p className='text-xs text-muted-foreground'>
            Selected {selected.length}/5
          </p>
        )}
      </CardContent>
    </Card>
  )
}

export function LearningPage() {
  const client = useQueryClient()
  const [trainIds, setTrainIds] = useState<string[]>([])
  const [validationIds, setValidationIds] = useState<string[]>([])
  const [policyId, setPolicyId] = useState<string>('')
  const [report, setReport] = useState<Record<string, unknown> | null>(null)
  const summary = useQuery({
    queryKey: ['learning-summary'],
    queryFn: api.learningSummary,
  })
  const experiences = useQuery({
    queryKey: ['learning-experiences'],
    queryFn: api.learningExperiences,
  })
  const policies = useQuery({
    queryKey: ['learning-policies'],
    queryFn: api.learningPolicies,
  })
  const evaluations = useQuery({
    queryKey: ['evaluations'],
    queryFn: api.evaluations,
  })
  const currentPolicy =
    policies.data?.items.find((item) => item.id === policyId) ??
    policies.data?.items[0]

  const refreshLearning = () => {
    void client.invalidateQueries({ queryKey: ['learning-experiences'] })
    void client.invalidateQueries({ queryKey: ['learning-policies'] })
  }
  const importRun = useMutation({
    mutationFn: api.importLearningExperiences,
    onSuccess: (result) => {
      toast.success(
        `Imported TRAIN experiences: ${String(result.created ?? 0)}`
      )
      refreshLearning()
    },
    onError: (error) => toast.error(error.message),
  })
  const review = useMutation({
    mutationFn: ({
      id,
      status,
    }: {
      id: string
      status: 'APPROVED' | 'REJECTED'
    }) => api.reviewLearningExperience(id, status),
    onSuccess: () => {
      toast.success('Experience review saved.')
      refreshLearning()
    },
    onError: (error) => toast.error(error.message),
  })
  const train = useMutation({
    mutationFn: api.trainLearningPolicy,
    onSuccess: (policy: LearnedPolicy) => {
      setPolicyId(policy.id)
      toast.success('Frozen TRAIN policy created.')
      refreshLearning()
      setReport(null)
    },
    onError: (error) => toast.error(error.message),
  })
  const evaluate = useMutation({
    mutationFn: ({ id, runIds }: { id: string; runIds: string[] }) =>
      api.evaluateLearningPolicy(id, runIds),
    onSuccess: (value) => {
      setReport(value)
      toast.success('Independent VALIDATION replay completed.')
    },
    onError: (error) => toast.error(error.message),
  })
  const compare = useMutation({
    mutationFn: api.compareExperienceModes,
    onSuccess: (value) => {
      setReport(value)
      toast.success('Experience mode comparison completed.')
    },
    onError: (error) => toast.error(error.message),
  })

  const runs = evaluations.data?.items ?? []
  const trainReady = hasCompleteStrategySet(trainIds, runs)
  const validationReady = hasCompleteStrategySet(validationIds, runs)
  return (
    <div className='min-h-svh bg-background'>
      <Header fixed>
        <div>
          <h1 className='text-lg font-semibold'>Agent Learning Lab</h1>
          <p className='hidden text-xs text-muted-foreground sm:block'>
            Reward design, reviewed experience, and CPU policy evaluation
          </p>
        </div>
      </Header>
      <main
        id='main-content'
        className='mx-auto w-full max-w-[1440px] space-y-6 p-4 pb-12 md:p-6 lg:p-8'
      >
        <section className='grid grid-cols-1 gap-4 lg:grid-cols-3'>
          <Card className='lg:col-span-2'>
            <CardHeader>
              <CardTitle className='flex items-center gap-2'>
                <BrainCircuit className='size-5' />
                Research controls
              </CardTitle>
              <CardDescription>
                Local deterministic and fixture evidence only. These controls do
                not call a model provider.
              </CardDescription>
            </CardHeader>
            <CardContent className='grid grid-cols-1 gap-3 sm:grid-cols-2'>
              <Info
                label='Reward version'
                value={summary.data?.reward_version ?? 'Loading'}
              />
              <Info
                label='Policy algorithm'
                value={summary.data?.policy_algorithm ?? 'Loading'}
              />
              <Info
                label='Fit / evaluate'
                value={`${summary.data?.training_split ?? 'TRAIN'} / ${summary.data?.evaluation_split ?? 'VALIDATION'}`}
              />
              <Info
                label='Held-out data'
                value={summary.data?.held_out_test ?? 'STATUS UNKNOWN'}
              />
              <Info
                label='Exposure note'
                value={
                  summary.data?.held_out_test_note ??
                  'Dataset exposure status is not available.'
                }
              />
              <Info
                label='Model-weight training'
                value={summary.data?.model_weight_training ?? 'NOT_EXECUTED'}
              />
              <Info
                label='Live model calls'
                value={String(summary.data?.live_model_calls ?? 0)}
              />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Workflow</CardTitle>
              <CardDescription>
                Use existing evaluation runs as evidence.
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-3 text-sm text-muted-foreground'>
              <p>
                Run all five strategies on TRAIN, import and approve synthetic
                experience, fit a frozen router, then replay all five strategies
                on VALIDATION.
              </p>
              <Link
                className='text-primary underline underline-offset-4'
                to='/evaluation'
              >
                Open Evaluation
              </Link>
              <p>
                Agent Lightning exports are allowlisted and clearly marked
                ineligible until real token-level model traces exist.
              </p>
            </CardContent>
          </Card>
        </section>

        <section className='grid grid-cols-1 gap-6 xl:grid-cols-2'>
          <div className='space-y-4'>
            <RunSelector
              title='1 · Training evidence'
              split='TRAIN'
              runs={runs}
              selected={trainIds}
              onChange={setTrainIds}
            />
            <div className='flex flex-wrap gap-2'>
              <Button
                disabled={!trainReady || train.isPending}
                onClick={() => train.mutate(trainIds)}
              >
                <GraduationCap />
                Fit CPU strategy router
              </Button>
              {trainIds.map((id) => (
                <Button
                  key={id}
                  size='sm'
                  variant='outline'
                  disabled={importRun.isPending}
                  onClick={() => importRun.mutate(id)}
                  title={`Import TRAIN experiences from ${id}`}
                >
                  Import {id.slice(0, 6)}
                </Button>
              ))}
            </div>
          </div>
          <div className='space-y-4'>
            <RunSelector
              title='2 · Independent evaluation'
              split='VALIDATION'
              runs={runs}
              selected={validationIds}
              onChange={setValidationIds}
            />
            <div className='flex flex-wrap items-center gap-2'>
              <select
                className='h-9 max-w-full rounded-md border bg-background px-2 text-sm'
                value={currentPolicy?.id ?? ''}
                onChange={(event) => setPolicyId(event.target.value)}
                aria-label='Frozen policy'
              >
                <option value=''>Select frozen policy</option>
                {policies.data?.items.map((policy) => (
                  <option key={policy.id} value={policy.id}>
                    {policy.created_at.slice(0, 16)} · {policy.algorithm}
                  </option>
                ))}
              </select>
              <Button
                variant='outline'
                disabled={
                  !validationReady || !currentPolicy || evaluate.isPending
                }
                onClick={() =>
                  currentPolicy &&
                  evaluate.mutate({
                    id: currentPolicy.id,
                    runIds: validationIds,
                  })
                }
              >
                Compare routers
              </Button>
              <Button
                variant='secondary'
                disabled={!validationReady || compare.isPending}
                onClick={() => compare.mutate(validationIds)}
              >
                Compare experience modes
              </Button>
            </div>
          </div>
        </section>

        <Card>
          <CardHeader>
            <CardTitle>Reviewed experience store</CardTitle>
            <CardDescription>
              Only approved synthetic TRAIN records are eligible for retrieval.
              Imports never include the trip request or raw tool arguments.
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-3'>
            {experiences.isPending ? (
              <p className='text-sm text-muted-foreground'>
                Loading experience records…
              </p>
            ) : experiences.error ? (
              <p role='alert' className='text-sm text-destructive'>
                {experiences.error.message}
              </p>
            ) : (experiences.data?.items.length ?? 0) === 0 ? (
              <p className='text-sm text-muted-foreground'>
                No imported experiences. Select TRAIN runs above and import them
                for review.
              </p>
            ) : (
              experiences.data?.items.map((item) => (
                <article
                  key={item.id}
                  className='flex flex-col gap-3 rounded-lg border p-3 sm:flex-row sm:items-center'
                >
                  <div className='min-w-0 flex-1'>
                    <p className='font-medium'>
                      {item.task_category} · {item.experience_type} ·{' '}
                      {item.outcome}
                    </p>
                    <p className='text-xs break-all text-muted-foreground'>
                      {item.strategy} · {item.scenario_id} · reward{' '}
                      {item.reward_value ?? 'not recorded'} ·{' '}
                      {item.review_status}
                    </p>
                    {item.failure_category && (
                      <p className='mt-1 text-xs text-destructive'>
                        Failure: {item.failure_category}
                      </p>
                    )}
                  </div>
                  {item.review_status === 'PENDING' && (
                    <div className='flex gap-2'>
                      <Button
                        size='sm'
                        variant='outline'
                        disabled={review.isPending}
                        onClick={() =>
                          review.mutate({ id: item.id, status: 'APPROVED' })
                        }
                      >
                        <Check />
                        Approve
                      </Button>
                      <Button
                        size='sm'
                        variant='ghost'
                        disabled={review.isPending}
                        onClick={() =>
                          review.mutate({ id: item.id, status: 'REJECTED' })
                        }
                      >
                        <X />
                        Reject
                      </Button>
                    </div>
                  )}
                  <a
                    className='text-sm text-primary underline underline-offset-4'
                    href={`/api/learning/agent-lightning/export/${String(item.provenance.evaluation_run_id ?? '')}`}
                  >
                    <Download className='mr-1 inline size-3.5' />
                    TRAIN handoff
                  </a>
                </article>
              ))
            )}
          </CardContent>
        </Card>

        {report && (
          <Card>
            <CardHeader>
              <CardTitle>Validation report</CardTitle>
              <CardDescription>
                Offline paired replay over held-out-from-training VALIDATION
                outcomes. This is not a live agent run.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <pre className='max-h-[34rem] overflow-auto rounded-md bg-muted p-4 text-xs'>
                {JSON.stringify(report, null, 2)}
              </pre>
            </CardContent>
          </Card>
        )}
      </main>
    </div>
  )
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className='rounded-lg border p-3'>
      <p className='text-xs text-muted-foreground'>{label}</p>
      <p className='mt-1 text-sm font-medium break-words'>{value}</p>
    </div>
  )
}
