import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { ArrowRight, FlaskConical, MapPinned, ShieldCheck } from 'lucide-react'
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
import { api, type EvaluationRun } from './api'

type DemoScenario = {
  id: string
  title: string
  description: string
  model: string
  data: string
  independentValidation: string | ((context: DemoContext) => string)
  limitations: string
  target:
    | 'template'
    | 'trips'
    | 'evaluation'
    | 'tools'
    | 'research'
    | 'learning'
  template?: string
  status: (context: DemoContext) => string
}

type DemoContext = {
  runs: EvaluationRun[]
  hasValidationSet: boolean
  hasLearnedPolicy: boolean
}

function splitOf(run: EvaluationRun): string {
  const manifest = run.manifest as
    | { configuration?: { selected_split?: string } }
    | undefined
  return manifest?.configuration?.selected_split ?? ''
}

const demos: DemoScenario[] = [
  {
    id: 'basic-travel-planning',
    title: '1 · Basic travel planning',
    description:
      'Auckland to Rotorua, two days, driving, and a capped NZD budget.',
    model: 'Fixture planner · no live model call',
    data: 'Static NZ reference places plus simulated routes, availability, and cost estimates.',
    independentValidation:
      'The local planner checks dates, budget accounting, required/excluded places, and configured driving limits.',
    limitations:
      'Provider availability and real prices are not verified. The template is not a booking.',
    target: 'template',
    template: 'basic',
    status: () => 'READY · NOT RUN',
  },
  {
    id: 'south-island-road-trip',
    title: '2 · South Island road trip',
    description:
      'Christchurch to Queenstown over four days, with a Wānaka stop and a daily driving cap.',
    model: 'Fixture planner · no live model call',
    data: 'Static place references and simulated travel estimates.',
    independentValidation:
      'The local planner checks the trip’s structured constraints; it does not validate current road conditions.',
    limitations:
      'No live ferry, accommodation, road, or price availability is used.',
    target: 'template',
    template: 'south-island',
    status: () => 'READY · NOT RUN',
  },
  {
    id: 'infeasible-request',
    title: '3 · Infeasible request',
    description:
      'Test a Christchurch to Queenstown route with a 30-minute daily driving limit.',
    model: 'Fixture planner · no live model call',
    data: 'Static place references and a synthetic route estimate.',
    independentValidation:
      'The route solver and independent itinerary checks report whether the hard time limit can be met.',
    limitations:
      'The case checks a narrow solver conflict; it is not an independent real-world travel benchmark.',
    target: 'template',
    template: 'infeasible',
    status: () => 'READY · NOT RUN',
  },
  {
    id: 'dynamic-replanning',
    title: '4 · Dynamic replanning',
    description:
      'Save a flexible trip, revise a constraint, and compare the new itinerary revision.',
    model: 'Fixture planner · no live model call',
    data: 'Simulated local travel data.',
    independentValidation:
      'The app records plan revisions and checks each generated itinerary against the current structured request.',
    limitations:
      'A real closure or route disruption is not fetched automatically; the user supplies the changed condition.',
    target: 'trips',
    status: () => 'READY · REQUIRES A SAVED TRIP',
  },
  {
    id: 'personalized-planning',
    title: '5 · Personalized planning',
    description:
      'Open a request with explicit, reviewable preferences for a scenic South Island trip.',
    model: 'Fixture planner · no live model call',
    data: 'Saved confirmed preferences where present; otherwise an explicit synthetic example plus static place references.',
    independentValidation:
      'The request keeps explicit preferences separate from one-trip constraints.',
    limitations:
      'Without saved preferences, the template uses a synthetic example. It does not write anything to long-term memory.',
    target: 'template',
    template: 'personalized',
    status: () => 'READY · NOT RUN',
  },
  {
    id: 'multi-agent-planning',
    title: '6 · Multi-agent planning',
    description:
      'Inspect the sequential, supervisor-worker, and parallel research strategies.',
    model: 'Deterministic fixture agents · no live model calls',
    data: 'Synthetic planning scenarios and simulated tool outputs.',
    independentValidation: (context) =>
      context.runs.some(
        (run) =>
          run.strategy.startsWith('MULTI_AGENT_') && run.status === 'completed'
      )
        ? 'Existing multi-agent runs include independent itinerary checks.'
        : 'No completed multi-agent evaluation is recorded yet.',
    limitations:
      'Local fixture orchestration does not model provider latency or prove that multiple agents improve quality.',
    target: 'evaluation',
    status: (context) =>
      context.runs.some(
        (run) =>
          run.strategy.startsWith('MULTI_AGENT_') && run.status === 'completed'
      )
        ? 'EXISTING FIXTURE RUNS'
        : 'NOT_RUN',
  },
  {
    id: 'real-world-tools',
    title: '7 · Real-world tools',
    description:
      'Open the read-only provider registry and manually request a supported observation.',
    model: 'No model call; provider lookup is user initiated.',
    data: 'Live data only when an enabled provider request is explicitly run; the page does not call providers on load.',
    independentValidation:
      'Provider response metadata and source links are displayed for manual review.',
    limitations:
      'Observations are not automatically merged into itineraries. Availability, licensing, and rate limits apply.',
    target: 'tools',
    status: () => 'MANUAL · NO LOOKUP RUN',
  },
  {
    id: 'agent-research-comparison',
    title: '8 · Agent research comparison',
    description:
      'Compare compatible recorded strategy runs on the same dataset, source revision, and split.',
    model:
      'Fixture agents; direct LLM, ReAct, Plan-and-Execute, Reflection, and Hybrid are not run.',
    data: 'Versioned synthetic evaluation data.',
    independentValidation:
      'Uses the stored VALIDATION split and paired scenario outcomes; HELD_OUT_TEST stays sealed.',
    limitations:
      'Paired fixture replay is not a new adaptive trajectory or a live-agent comparison.',
    target: 'research',
    status: (context) =>
      context.hasValidationSet ? 'EXISTING VALIDATION RESULTS' : 'NOT_RUN',
  },
  {
    id: 'learned-policy',
    title: '9 · Learned policy',
    description:
      'Inspect the frozen CPU category router and its independent VALIDATION replay.',
    model: 'CPU policy only · no LLM weights updated',
    data: 'Synthetic TRAIN experiences and stored VALIDATION outcomes.',
    independentValidation:
      'The frozen TRAIN policy is replayed against the disjoint VALIDATION split.',
    limitations:
      'This is not online reinforcement learning, exploration, or evidence of generalization beyond fixtures.',
    target: 'learning',
    status: (context) =>
      context.hasLearnedPolicy && context.hasValidationSet
        ? 'EXISTING OFFLINE REPLAY'
        : 'NOT_RUN',
  },
]

export function DemonstrationsPage() {
  const runsQuery = useQuery({
    queryKey: ['evaluations'],
    queryFn: api.evaluations,
  })
  const policiesQuery = useQuery({
    queryKey: ['learning-policies'],
    queryFn: api.learningPolicies,
  })
  const runs = runsQuery.data?.items ?? []
  const validationGroups = new Map<
    string,
    {
      datasetVersion: string
      datasetSha: string
      sourceSha: string
      strategies: Set<string>
    }
  >()
  for (const run of runs) {
    const summary = run.summary as
      | { dataset_sha256?: string; source_git_sha?: string }
      | undefined
    if (
      run.status !== 'completed' ||
      run.dataset_version !== 'planning-research-v2' ||
      splitOf(run) !== 'VALIDATION'
    )
      continue
    if (!summary?.dataset_sha256 || !summary.source_git_sha) continue
    const key = [
      run.dataset_version,
      summary.dataset_sha256,
      summary.source_git_sha,
      splitOf(run),
    ].join('|')
    const group = validationGroups.get(key) ?? {
      datasetVersion: run.dataset_version,
      datasetSha: summary.dataset_sha256,
      sourceSha: summary.source_git_sha,
      strategies: new Set<string>(),
    }
    group.strategies.add(run.strategy)
    validationGroups.set(key, group)
  }
  const requiredValidationStrategies = [
    'DETERMINISTIC_OR_TOOLS_BASELINE',
    'LANGGRAPH_FIXTURE_AGENT',
    'MULTI_AGENT_SEQUENTIAL_SPECIALISTS',
    'MULTI_AGENT_SUPERVISOR_WORKERS',
    'MULTI_AGENT_PARALLEL_RESEARCH',
  ]
  const completeValidationGroup = [...validationGroups.values()].find((group) =>
    requiredValidationStrategies.every((strategy) =>
      group.strategies.has(strategy)
    )
  )
  const matchingFrozenPolicy =
    completeValidationGroup &&
    (policiesQuery.data?.items ?? []).some(
      (policy) =>
        policy.status === 'FROZEN' &&
        policy.training_split === 'TRAIN' &&
        policy.dataset_version === completeValidationGroup.datasetVersion &&
        policy.dataset_sha256 === completeValidationGroup.datasetSha &&
        policy.source_git_sha === completeValidationGroup.sourceSha
    )
  const context: DemoContext = {
    runs,
    hasValidationSet: Boolean(completeValidationGroup),
    hasLearnedPolicy: Boolean(matchingFrozenPolicy),
  }

  return (
    <div className='min-h-svh bg-background'>
      <Header fixed>
        <div className='min-w-0'>
          <h1 className='truncate text-lg font-semibold'>
            Demonstration Scenarios
          </h1>
          <p className='hidden text-xs text-muted-foreground sm:block'>
            Nine guided workflows with their evidence and limits
          </p>
        </div>
      </Header>
      <main
        id='main-content'
        className='mx-auto w-full max-w-[1440px] space-y-6 p-4 pb-12 md:p-6 lg:p-8'
      >
        <div className='rounded-xl border bg-muted/30 p-4 text-sm leading-6'>
          <p className='font-medium'>Demo integrity</p>
          <p className='text-muted-foreground'>
            A template is not a completed result. Every card identifies whether
            its data is simulated or live, what validation runs, and what
            remains unverified. Trip templates only populate the form; nothing
            is saved or planned until you choose an action.
          </p>
        </div>
        {runsQuery.error && (
          <p role='alert' className='text-sm text-destructive'>
            {runsQuery.error.message}
          </p>
        )}
        <section className='grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3'>
          {demos.map((demo) => (
            <Card key={demo.id} className='min-w-0'>
              <CardHeader>
                <div className='flex items-start justify-between gap-3'>
                  <CardTitle className='text-base'>{demo.title}</CardTitle>
                  <Badge
                    variant={
                      demo.status(context).includes('NOT RUN') ||
                      demo.status(context).includes('NO LOOKUP')
                        ? 'outline'
                        : 'secondary'
                    }
                  >
                    {demo.status(context)}
                  </Badge>
                </div>
                <CardDescription>{demo.description}</CardDescription>
              </CardHeader>
              <CardContent className='flex h-full flex-col gap-3 text-sm'>
                <Detail label='Model' value={demo.model} />
                <Detail label='Data' value={demo.data} />
                <Detail
                  label='Independent validation'
                  value={
                    typeof demo.independentValidation === 'function'
                      ? demo.independentValidation(context)
                      : demo.independentValidation
                  }
                />
                <Detail label='Known limitation' value={demo.limitations} />
                <div className='pt-1'>
                  {demo.target === 'template' && demo.template && (
                    <Button asChild size='sm'>
                      <Link to='/new-trip' search={{ demo: demo.template }}>
                        Open trip template <ArrowRight />
                      </Link>
                    </Button>
                  )}
                  {demo.target === 'trips' && (
                    <Button asChild size='sm' variant='outline'>
                      <Link to='/trips'>
                        Choose or create a trip <ArrowRight />
                      </Link>
                    </Button>
                  )}
                  {demo.target === 'evaluation' && (
                    <Button asChild size='sm' variant='outline'>
                      <Link to='/evaluation'>
                        Open Evaluation Lab <FlaskConical />
                      </Link>
                    </Button>
                  )}
                  {demo.target === 'tools' && (
                    <Button asChild size='sm' variant='outline'>
                      <Link to='/tools'>
                        Open read-only tools <MapPinned />
                      </Link>
                    </Button>
                  )}
                  {demo.target === 'research' && (
                    <Button asChild size='sm' variant='outline'>
                      <Link to='/research'>
                        Open research dashboard <ShieldCheck />
                      </Link>
                    </Button>
                  )}
                  {demo.target === 'learning' && (
                    <Button asChild size='sm' variant='outline'>
                      <Link to='/learning'>
                        Open Learning Lab <ArrowRight />
                      </Link>
                    </Button>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </section>
      </main>
    </div>
  )
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div className='min-w-0'>
      <p className='text-xs font-medium text-muted-foreground'>{label}</p>
      <p className='mt-0.5 break-words'>{value}</p>
    </div>
  )
}
