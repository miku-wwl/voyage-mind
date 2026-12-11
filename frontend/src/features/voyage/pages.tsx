import {
  Children,
  cloneElement,
  isValidElement,
  lazy,
  Suspense,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from '@tanstack/react-router'
import {
  Activity,
  Archive,
  ArrowLeft,
  ArrowRight,
  Bookmark,
  Check,
  CircleAlert,
  Clock3,
  Compass,
  ExternalLink,
  MapPin,
  Moon,
  Play,
  Plus,
  RefreshCw,
  Search,
  Sun,
  Trash2,
  X,
} from 'lucide-react'
import { toast } from 'sonner'
import { useTheme } from '@/context/theme-provider'
import { useWorkspaceMode } from '@/context/use-workspace-mode'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Header } from '@/components/layout/header'
import {
  api,
  formatDate,
  money,
  type AgentEvent,
  type AgentRun,
  type Itinerary,
  type LayeredMemory,
  type MemoryEvaluation,
  type Place,
  type Preference,
  type ProviderObservation,
  type SavedPlace,
  type Trip,
  type TripRequest,
} from './api'
import { createDemoTripRequest } from './demo-templates'
import {
  displayedRunStatus,
  hasUnconfirmedUsage,
  mergeRunEvents,
  runLatency,
  terminalRunStatuses,
} from './run-state'

const ItineraryMap = lazy(() => import('./itinerary-map'))

const panel = 'rounded-xl border bg-card text-card-foreground shadow-sm'
const fieldLabel = 'mb-1.5 block text-sm font-medium'
const muted = 'text-sm text-muted-foreground'
const isLiveModelProvider = (provider: string) =>
  ['OPENAI_COMPATIBLE', 'DEEPSEEK_API', 'LOCAL_MODEL', 'AWS_BEDROCK'].includes(
    provider
  )
const inputClass = 'h-10'

function PageFrame({
  title,
  description,
  action,
  children,
}: {
  title: string
  description?: string
  action?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div className='min-h-svh bg-background'>
      <Header fixed>
        <div className='min-w-0'>
          <h1 className='truncate text-lg font-semibold'>{title}</h1>
          {description && (
            <p className='hidden truncate text-xs text-muted-foreground sm:block'>
              {description}
            </p>
          )}
        </div>
        {action && (
          <div className='ml-auto flex items-center gap-2'>{action}</div>
        )}
      </Header>
      <main
        id='main-content'
        className='mx-auto w-full max-w-[1440px] space-y-6 p-4 pb-12 md:p-6 lg:p-8'
      >
        {children}
      </main>
    </div>
  )
}

function LoadingCard({
  label = 'Loading workspace data…',
}: {
  label?: string
}) {
  return (
    <div
      className={`${panel} flex min-h-40 items-center justify-center p-8 text-sm text-muted-foreground`}
      role='status'
    >
      {label}
    </div>
  )
}

function ErrorNotice({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div
      className='flex flex-col gap-3 rounded-lg border border-destructive/40 bg-destructive/5 p-4 text-sm'
      role='alert'
    >
      <div className='flex items-start gap-2'>
        <CircleAlert className='mt-0.5 size-4 text-destructive' />
        <div>
          <p className='font-medium'>Could not load this view</p>
          <p className='mt-1 text-muted-foreground'>{error.message}</p>
        </div>
      </div>
      {retry && (
        <Button size='sm' variant='outline' onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  )
}

function EmptyState({
  title,
  detail,
  action,
}: {
  title: string
  detail: string
  action?: React.ReactNode
}) {
  return (
    <div className='flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card/50 p-8 text-center'>
      <Compass className='size-8 text-muted-foreground' />
      <p className='font-medium'>{title}</p>
      <p className='max-w-md text-sm text-muted-foreground'>{detail}</p>
      {action}
    </div>
  )
}

function StatusPill({ status }: { status: string }) {
  const tones: Record<string, string> = {
    completed: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
    planned: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
    running: 'bg-blue-500/10 text-blue-700 dark:text-blue-400',
    queued: 'bg-blue-500/10 text-blue-700 dark:text-blue-400',
    failed: 'bg-destructive/10 text-destructive',
    interrupted: 'bg-amber-500/10 text-amber-700 dark:text-amber-400',
    timed_out: 'bg-amber-500/10 text-amber-700 dark:text-amber-400',
    recovery_required: 'bg-amber-500/10 text-amber-700 dark:text-amber-400',
    cancelled: 'bg-muted text-muted-foreground',
    draft: 'bg-muted text-muted-foreground',
    awaiting_clarification:
      'bg-amber-500/10 text-amber-700 dark:text-amber-400',
    needs_clarification: 'bg-amber-500/10 text-amber-700 dark:text-amber-400',
  }
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium ${tones[status] ?? 'bg-muted text-muted-foreground'}`}
    >
      {status.replace(/_/g, ' ')}
    </span>
  )
}

function MetricCard({
  label,
  value,
  hint,
  icon: Icon,
}: {
  label: string
  value: string | number
  hint?: string
  icon: typeof Compass
}) {
  return (
    <Card className='gap-4'>
      <CardHeader className='flex flex-row items-center justify-between gap-2 pb-0'>
        <CardDescription>{label}</CardDescription>
        <Icon className='size-4 text-muted-foreground' />
      </CardHeader>
      <CardContent>
        <p className='text-2xl font-semibold tracking-tight'>{value}</p>
        {hint && <p className='mt-1 text-xs text-muted-foreground'>{hint}</p>}
      </CardContent>
    </Card>
  )
}

export function OverviewPage() {
  const { mode } = useWorkspaceMode()
  const overview = useQuery({
    queryKey: ['overview'],
    queryFn: api.overview,
    refetchInterval: 5000,
  })
  const trips = useQuery({ queryKey: ['trips'], queryFn: () => api.trips() })
  if (overview.isPending)
    return (
      <PageFrame
        title='Overview'
        description='Your local travel planning workspace'
      >
        <LoadingCard />
      </PageFrame>
    )
  if (overview.error)
    return (
      <PageFrame title='Overview'>
        <ErrorNotice
          error={overview.error}
          retry={() => void overview.refetch()}
        />
      </PageFrame>
    )
  const data = overview.data
  const latestTrips = trips.data?.items.slice(0, 4) ?? []
  return (
    <PageFrame
      title='Overview'
      description='A clear view of trips, planning activity, and recorded results'
      action={
        <Button asChild>
          <Link to='/new-trip' search={{ demo: undefined }}>
            <Plus /> Create new trip
          </Link>
        </Button>
      }
    >
      <div className='flex flex-col justify-between gap-4 rounded-2xl border bg-gradient-to-br from-card to-muted/30 p-6 md:flex-row md:items-center md:p-8'>
        <div className='max-w-2xl'>
          <p className='mb-2 text-sm font-medium text-primary'>
            VoyageMind · Local {mode} mode
          </p>
          <h2 className='text-2xl font-semibold tracking-tight md:text-3xl'>
            Plan with constraints. Verify every estimate.
          </h2>
          <p className='mt-3 text-sm leading-6 text-muted-foreground'>
            Create a trip request and let the LangGraph runtime gather simulated
            travel options, solve a route, and check the result against your
            constraints.
          </p>
        </div>
        <div className='flex shrink-0 flex-col gap-2 sm:flex-row'>
          <Button asChild>
            <Link to='/new-trip' search={{ demo: undefined }}>
              Start a trip <ArrowRight />
            </Link>
          </Button>
          <Button asChild variant='outline'>
            <Link to='/agent-activity'>View agent activity</Link>
          </Button>
        </div>
      </div>
      <div className='grid gap-4 sm:grid-cols-2 xl:grid-cols-4'>
        <MetricCard
          label='Active trips'
          value={data.active_trips}
          hint='Drafts and current planning work'
          icon={MapPin}
        />
        <MetricCard
          label='Completed plans'
          value={data.completed_trips}
          hint='Persisted itinerary revisions'
          icon={Check}
        />
        <MetricCard
          label='Saved places'
          value={data.saved_places}
          hint='Your explicit place collection'
          icon={Bookmark}
        />
        <MetricCard
          label='Planning success'
          value={
            data.planning_success_rate === null
              ? '—'
              : `${Math.round(data.planning_success_rate * 100)}%`
          }
          hint={
            data.planning_success_rate === null
              ? 'No completed runs yet'
              : 'Completed runs / terminal runs'
          }
          icon={Activity}
        />
      </div>
      <div className='grid min-w-0 grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)]'>
        <Card className='min-w-0'>
          <CardHeader>
            <CardTitle>My trips</CardTitle>
            <CardDescription>
              Recent requests saved to PostgreSQL
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-3'>
            {trips.isPending && <p className={muted}>Loading trips…</p>}
            {trips.error && (
              <ErrorNotice
                error={trips.error}
                retry={() => void trips.refetch()}
              />
            )}
            {!trips.isPending && !trips.error && latestTrips.length === 0 && (
              <EmptyState
                title='Your first trip starts here'
                detail='Save a request to keep its constraints and planning history together.'
                action={
                  <Button asChild size='sm'>
                    <Link to='/new-trip' search={{ demo: undefined }}>
                      Create a trip
                    </Link>
                  </Button>
                }
              />
            )}
            {latestTrips.map((trip) => (
              <TripRow key={trip.id} trip={trip} />
            ))}
            {(trips.data?.total ?? 0) > 4 && (
              <Button asChild size='sm' variant='ghost'>
                <Link to='/trips'>
                  View all trips <ArrowRight />
                </Link>
              </Button>
            )}
          </CardContent>
        </Card>
        <Card className='min-w-0'>
          <CardHeader>
            <CardTitle>Recent agent runs</CardTitle>
            <CardDescription>Actual run state from the backend</CardDescription>
          </CardHeader>
          <CardContent className='space-y-3'>
            {data.recent_agent_runs.length === 0 && (
              <p className={muted}>
                No agent runs yet. Start a trip to see real tool calls and
                validation events.
              </p>
            )}
            {data.recent_agent_runs.map((run) => (
              <RunRow key={run.id} run={run} />
            ))}
            <div className='rounded-lg bg-muted/60 p-3 text-xs text-muted-foreground'>
              Provider:{' '}
              <span className='font-medium text-foreground'>
                {data.model_provider}
              </span>{' '}
              · Data:{' '}
              <span className='font-medium text-foreground'>
                {data.data_mode}
              </span>
            </div>
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Evaluation baseline</CardTitle>
          <CardDescription>Results from recorded scenario runs</CardDescription>
        </CardHeader>
        <CardContent>
          {data.recent_evaluations.length === 0 ? (
            <div className='flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between'>
              <p className={muted}>
                No evaluation results yet. Run the fixed NZ reference dataset to
                establish a repeatable baseline.
              </p>
              <Button asChild variant='outline'>
                <Link to='/evaluation'>Open evaluation</Link>
              </Button>
            </div>
          ) : (
            <div className='grid gap-3 sm:grid-cols-2 lg:grid-cols-3'>
              {data.recent_evaluations.map((item) => (
                <Link
                  key={item.id}
                  to='/evaluation'
                  className='rounded-lg border p-4 transition-colors hover:bg-accent'
                >
                  <div className='flex items-center justify-between gap-2'>
                    <span className='font-medium'>{item.dataset_version}</span>
                    <StatusPill status={item.status} />
                  </div>
                  <p className='mt-2 text-xs text-muted-foreground'>
                    {item.summary?.scenario_count ?? '—'} scenarios ·{' '}
                    {item.summary?.task_success_rate
                      ? `${Math.round(Number(item.summary.task_success_rate) * 100)}% task success`
                      : 'baseline result'}
                  </p>
                </Link>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </PageFrame>
  )
}

function TripRow({
  trip,
  trailing,
}: {
  trip: Trip
  trailing?: React.ReactNode
}) {
  return (
    <div className='flex flex-col gap-3 rounded-lg border p-4 sm:flex-row sm:items-center sm:justify-between'>
      <div className='min-w-0'>
        <div className='flex flex-wrap items-center gap-2'>
          <Link
            to='/trips/$tripId'
            params={{ tripId: trip.id }}
            className='truncate font-medium hover:underline'
          >
            {trip.title}
          </Link>
          <StatusPill status={trip.status} />
        </div>
        <p className='mt-1 truncate text-xs text-muted-foreground'>
          {trip.request.origin || 'Origin not set'} →{' '}
          {trip.request.destination || 'Destination not set'} ·{' '}
          {formatDate(trip.request.start_date)} to{' '}
          {formatDate(trip.request.end_date)} · Revision {trip.current_revision}
        </p>
      </div>
      <div className='flex shrink-0 items-center gap-2'>
        {trailing}
        <Button asChild size='sm' variant='outline'>
          <Link to='/trips/$tripId' params={{ tripId: trip.id }}>
            Open <ArrowRight />
          </Link>
        </Button>
      </div>
    </div>
  )
}

function RunRow({ run, tripTitle }: { run: AgentRun; tripTitle?: string }) {
  return (
    <div className='flex items-center justify-between gap-3 rounded-lg border p-3'>
      <div className='min-w-0'>
        <p className='truncate text-sm font-medium'>
          {tripTitle || `Trip ${run.trip_id.slice(0, 8)}`}
        </p>
        <p className='mt-1 truncate text-xs text-muted-foreground'>
          {run.strategy} · {run.model_provider} ·{' '}
          {run.latency_ms === null ? 'running' : `${run.latency_ms} ms`}
        </p>
      </div>
      <StatusPill status={run.status} />
    </div>
  )
}

function defaultTripRequest(): TripRequest {
  return {
    goal: '',
    origin: '',
    destination: '',
    start_date: '',
    end_date: '',
    travellers: 1,
    currency: 'NZD',
    budget_total_minor: null,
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

function mergePreferenceSnapshot(
  template: string[],
  saved: string[]
): string[] {
  const byKey = new Map<string, string>()
  for (const item of [...template, ...saved]) {
    const separator = item.indexOf('=')
    if (separator > 0) byKey.set(item.slice(0, separator), item)
  }
  return [...byKey.values()]
}

function TripForm({
  onSaved,
  initialRequest,
  applyStoredPreferences = true,
}: {
  onSaved: (trip: Trip, plan: boolean) => void
  initialRequest?: TripRequest
  applyStoredPreferences?: boolean
}) {
  const [form, setForm] = useState<TripRequest>(
    () => initialRequest ?? defaultTripRequest()
  )
  const [mustVisit, setMustVisit] = useState(
    () => initialRequest?.must_visit.join(', ') ?? ''
  )
  const [excluded, setExcluded] = useState(
    () => initialRequest?.excluded_places.join(', ') ?? ''
  )
  const preferences = useQuery({
    queryKey: ['preferences'],
    queryFn: api.preferences,
  })
  const settings = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const savedPlaces = useQuery({
    queryKey: ['saved-places'],
    queryFn: () => api.savedPlaces(),
  })
  const layeredMemories = useQuery({
    queryKey: ['memory-entries'],
    queryFn: api.memoryEntries,
  })
  const preferencesApplied = useRef(false)
  useEffect(() => {
    if (!applyStoredPreferences) {
      preferencesApplied.current = true
      return
    }
    if (
      preferencesApplied.current ||
      !preferences.data ||
      !settings.data ||
      !savedPlaces.data ||
      !layeredMemories.data
    )
      return
    preferencesApplied.current = true
    const confirmed = preferences.data.filter(
      (item) => item.active && item.source_type === 'CONFIRMED_LONG_TERM_MEMORY'
    )
    const values = new Map(confirmed.map((item) => [item.key, item.value]))
    const now = Date.now()
    const currentLayered = layeredMemories.data.filter(
      (item) =>
        item.memory_type === 'SEMANTIC' &&
        item.enabled &&
        item.user_confirmed &&
        (!item.expires_at || Date.parse(item.expires_at) > now)
    )
    const layeredGroups = new Map<string, LayeredMemory[]>()
    for (const item of currentLayered)
      layeredGroups.set(item.key, [
        ...(layeredGroups.get(item.key) ?? []),
        item,
      ])
    const safeLayered = [...layeredGroups.values()]
      .filter(
        (items) =>
          new Set(items.map((item) => JSON.stringify(item.value))).size === 1
      )
      .flat()
    const layeredValues = new Map(
      safeLayered.map((item) => [item.key, item.value])
    )
    const rememberedDestinations =
      layeredValues.get('preferred_destinations') ??
      values.get('preferred_destinations')
    const preferredDestinations = [
      ...(Array.isArray(rememberedDestinations)
        ? rememberedDestinations.filter(
            (item): item is string => typeof item === 'string'
          )
        : typeof rememberedDestinations === 'string'
          ? rememberedDestinations
              .split(',')
              .map((item) => item.trim())
              .filter(Boolean)
          : []),
      ...savedPlaces.data
        .filter((item) => item.preference_type === 'PREFERRED')
        .map((item) => item.place.city),
    ].filter(
      (item, index, all) =>
        all.findIndex(
          (candidate) =>
            candidate.toLocaleLowerCase() === item.toLocaleLowerCase()
        ) === index
    )
    const layeredKeys = new Set(safeLayered.map((item) => item.key))
    const preferenceSnapshot = confirmed
      .filter(
        (item) =>
          item.key !== 'preferred_destinations' && !layeredKeys.has(item.key)
      )
      .map((item) => `${item.key}=${JSON.stringify(item.value)}`)
    preferenceSnapshot.push(
      ...safeLayered
        .filter((item) => item.key !== 'preferred_destinations')
        .map((item) => `${item.key}=${JSON.stringify(item.value)}`)
    )
    if (preferredDestinations.length)
      preferenceSnapshot.push(
        `preferred_destinations=${JSON.stringify(preferredDestinations)}`
      )
    setExcluded(
      savedPlaces.data
        .filter((item) => item.preference_type === 'EXCLUDED')
        .map((item) => item.place.city)
        .join(', ')
    )
    const stringValue = (key: string) => {
      const value = layeredValues.get(key) ?? values.get(key)
      return typeof value === 'string' ? value : undefined
    }
    const numberValue = (key: string) => {
      const value = layeredValues.get(key) ?? values.get(key)
      return typeof value === 'number' && Number.isFinite(value)
        ? value
        : undefined
    }
    const transportation = stringValue('preferred_transportation')
    const allowedTransportation = [
      'driving',
      'public_transit',
      'flight',
      'mixed',
    ]
    setForm((current) => ({
      ...current,
      currency:
        stringValue('preferred_currency') ??
        settings.data.default_currency ??
        current.currency,
      transportation: allowedTransportation.includes(transportation ?? '')
        ? (transportation as TripRequest['transportation'])
        : current.transportation,
      travel_style: stringValue('travel_style') ?? current.travel_style,
      accommodation_preference:
        stringValue('accommodation_preference') ??
        current.accommodation_preference,
      max_daily_driving_minutes:
        numberValue('max_daily_driving_minutes') ??
        current.max_daily_driving_minutes,
      max_walking_distance_km:
        numberValue('max_walking_distance_km') ??
        current.max_walking_distance_km,
      confirmed_preferences: mergePreferenceSnapshot(
        current.confirmed_preferences,
        preferenceSnapshot
      ),
    }))
  }, [
    applyStoredPreferences,
    preferences.data,
    settings.data,
    savedPlaces.data,
    layeredMemories.data,
  ])
  const save = useMutation({
    mutationFn: async ({ plan }: { plan: boolean }) => {
      const created = await api.createTrip({
        ...form,
        origin: form.origin?.trim() || null,
        destination: form.destination?.trim() || null,
        start_date: form.start_date || null,
        end_date: form.end_date || null,
        budget_total_minor: form.budget_total_minor || null,
        must_visit: mustVisit
          .split(',')
          .map((part) => part.trim())
          .filter(Boolean),
        excluded_places: excluded
          .split(',')
          .map((part) => part.trim())
          .filter(Boolean),
      })
      if (plan) await api.planTrip(created.id)
      return { created, plan }
    },
    onSuccess: ({ created, plan }) => {
      toast.success(
        plan ? 'Trip saved and planning started.' : 'Trip request saved.'
      )
      onSaved(created, plan)
    },
    onError: (error) =>
      toast.error(
        error instanceof Error ? error.message : 'Could not save this request.'
      ),
  })
  const memoryKeyByField: Partial<Record<keyof TripRequest, string>> = {
    currency: 'preferred_currency',
    transportation: 'preferred_transportation',
    travel_style: 'travel_style',
    accommodation_preference: 'accommodation_preference',
    max_daily_driving_minutes: 'max_daily_driving_minutes',
    max_walking_distance_km: 'max_walking_distance_km',
  }
  const set = <K extends keyof TripRequest>(key: K, value: TripRequest[K]) =>
    setForm((current) => {
      const preferenceKey = memoryKeyByField[key]
      const matches = current.confirmed_preferences.find((item) =>
        item.startsWith(`${preferenceKey}=`)
      )
      const confirmedPreferences =
        preferenceKey &&
        matches &&
        matches.slice(preferenceKey.length + 1) !== JSON.stringify(value)
          ? current.confirmed_preferences.filter(
              (item) => !item.startsWith(`${preferenceKey}=`)
            )
          : current.confirmed_preferences
      return {
        ...current,
        [key]: value,
        confirmed_preferences: confirmedPreferences,
      }
    })
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate({ plan: true })
      }}
      className='grid gap-6 xl:grid-cols-[1fr_360px]'
    >
      <div className='space-y-6'>
        <Card>
          <CardHeader>
            <CardTitle>Describe your trip</CardTitle>
            <CardDescription>
              Write the goal in your own words. The structured fields below
              remain the source of hard constraints.
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-4'>
            <label className={fieldLabel} htmlFor='goal'>
              Travel goal <span className='text-destructive'>*</span>
            </label>
            <Textarea
              id='goal'
              required
              minLength={3}
              maxLength={2000}
              rows={4}
              placeholder='Plan a seven-day South Island road trip from Auckland under NZD 1,500. I prefer driving and no more than four hours of driving per day.'
              value={form.goal}
              onChange={(event) => set('goal', event.target.value)}
            />
            <p className={muted}>
              This text is saved as context; it does not auto-fill structured
              constraints. Prices, routes, and availability are simulated.
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Trip details</CardTitle>
            <CardDescription>
              Dates, budget, driving limits, and catalog place constraints are
              checked. Other preference fields are saved as context.
            </CardDescription>
          </CardHeader>
          <CardContent className='grid gap-4 sm:grid-cols-2'>
            <Field label='Origin'>
              <Input
                className={inputClass}
                placeholder='Auckland'
                value={form.origin ?? ''}
                onChange={(event) => set('origin', event.target.value)}
              />
            </Field>
            <Field label='Destination or region'>
              <Input
                className={inputClass}
                placeholder='Queenstown or South Island'
                value={form.destination ?? ''}
                onChange={(event) => set('destination', event.target.value)}
              />
            </Field>
            <Field label='Start date'>
              <Input
                className={inputClass}
                type='date'
                value={form.start_date ?? ''}
                onChange={(event) => {
                  set('start_date', event.target.value)
                  if (form.end_date && form.end_date <= event.target.value)
                    set('end_date', '')
                }}
              />
            </Field>
            <Field label='End date'>
              <Input
                className={inputClass}
                type='date'
                min={form.start_date ?? undefined}
                value={form.end_date ?? ''}
                onChange={(event) => set('end_date', event.target.value)}
              />
            </Field>
            <Field label='Travellers'>
              <Input
                className={inputClass}
                type='number'
                min={1}
                max={12}
                value={form.travellers}
                onChange={(event) =>
                  set('travellers', Number(event.target.value))
                }
              />
            </Field>
            <Field label='Currency'>
              <select
                className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                value={form.currency}
                onChange={(event) => set('currency', event.target.value)}
              >
                {['NZD', 'AUD', 'USD', 'EUR', 'GBP', 'JPY'].map((currency) => (
                  <option key={currency}>{currency}</option>
                ))}
              </select>
            </Field>
            <Field label='Total budget'>
              <Input
                className={inputClass}
                type='number'
                min={1}
                step='0.01'
                placeholder='1500.00'
                value={
                  form.budget_total_minor ? form.budget_total_minor / 100 : ''
                }
                onChange={(event) =>
                  set(
                    'budget_total_minor',
                    event.target.value
                      ? Math.round(Number(event.target.value) * 100)
                      : null
                  )
                }
              />
              <p className='mt-1 text-xs text-muted-foreground'>
                Stored in integer minor units.
              </p>
            </Field>
            <Field label='Transportation'>
              <select
                className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                value={form.transportation}
                onChange={(event) =>
                  set(
                    'transportation',
                    event.target.value as TripRequest['transportation']
                  )
                }
              >
                {[
                  ['driving', 'Driving'],
                  ['public_transit', 'Public transit'],
                  ['flight', 'Flight'],
                  ['mixed', 'Mixed'],
                ].map(([value, label]) => (
                  <option value={value} key={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label='Agent strategy'>
              <select
                className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                value={form.planning_strategy}
                onChange={(event) => {
                  const planningStrategy = event.target
                    .value as TripRequest['planning_strategy']
                  setForm((current) => ({
                    ...current,
                    planning_strategy: planningStrategy,
                    reflection_rounds:
                      planningStrategy === 'SINGLE_AGENT_LANGGRAPH'
                        ? current.reflection_rounds
                        : 0,
                  }))
                }}
              >
                <option value='SINGLE_AGENT_LANGGRAPH'>
                  Single agent · LangGraph
                </option>
                <option value='MULTI_AGENT_SEQUENTIAL_SPECIALISTS'>
                  Multi-agent · Sequential specialists
                </option>
                <option value='MULTI_AGENT_SUPERVISOR_WORKERS'>
                  Multi-agent · Supervisor and workers
                </option>
                <option value='MULTI_AGENT_PARALLEL_RESEARCH'>
                  Multi-agent · Parallel research
                </option>
              </select>
              <p className='mt-1 text-xs text-muted-foreground'>
                Multi-agent modes share bounded tool and agent-call budgets,
                preserve worker results, and independently validate the
                assembled itinerary. Live model calls remain subject to the
                configured provider budget.
              </p>
            </Field>
            <label className='flex items-start gap-3 rounded-md border p-3 text-sm sm:col-span-2'>
              <input
                className='mt-1 size-4 accent-primary'
                type='checkbox'
                checked={form.include_live_observations}
                onChange={(event) =>
                  set('include_live_observations', event.target.checked)
                }
              />
              <span>
                <span className='font-medium'>
                  Include live route and weather observations
                </span>
                <span className='mt-1 block text-xs leading-5 text-muted-foreground'>
                  Optional. Sends only reference-city coordinates to public
                  providers when live data is enabled on the server. Fresh
                  driving matrices and local-date forecasts can affect
                  deterministic planning; stale or missing evidence stays
                  unknown. Road estimates exclude live traffic and closures. No
                  address, booking, or payment request is sent.
                </span>
              </span>
            </label>
            {form.planning_strategy === 'SINGLE_AGENT_LANGGRAPH' && (
              <Field label='Validator-guided reflection rounds'>
                <select
                  className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                  value={form.reflection_rounds}
                  onChange={(event) =>
                    set(
                      'reflection_rounds',
                      Number(
                        event.target.value
                      ) as TripRequest['reflection_rounds']
                    )
                  }
                >
                  <option value={0}>Disabled</option>
                  <option value={1}>One bounded round</option>
                  <option value={2}>Up to two bounded rounds</option>
                </select>
                <p className='mt-1 text-xs text-muted-foreground'>
                  Runs only after an independent validation failure. Each
                  revision is schema-checked, solved, and validated again;
                  fixture mode uses a deterministic candidate expansion.
                </p>
              </Field>
            )}
            <Field label='Travel style'>
              <Input
                className={inputClass}
                value={form.travel_style}
                onChange={(event) => set('travel_style', event.target.value)}
              />
            </Field>
            <Field label='Accommodation preference'>
              <Input
                className={inputClass}
                value={form.accommodation_preference}
                onChange={(event) =>
                  set('accommodation_preference', event.target.value)
                }
              />
            </Field>
            <Field label='Max daily driving (minutes)'>
              <Input
                className={inputClass}
                type='number'
                min={0}
                max={600}
                value={form.max_daily_driving_minutes ?? ''}
                onChange={(event) =>
                  set(
                    'max_daily_driving_minutes',
                    event.target.value ? Number(event.target.value) : null
                  )
                }
              />
            </Field>
            <Field label='Max walking (km)'>
              <Input
                className={inputClass}
                type='number'
                min={0}
                step='0.5'
                value={form.max_walking_distance_km ?? ''}
                onChange={(event) =>
                  set(
                    'max_walking_distance_km',
                    event.target.value ? Number(event.target.value) : null
                  )
                }
              />
              <p className='mt-1 text-xs text-muted-foreground'>
                Saved, but not evaluated because this version has no venue
                walking routes.
              </p>
            </Field>
            <Field label='Must visit (comma separated)'>
              <Input
                className={inputClass}
                placeholder='Wānaka, Milford Sound'
                value={mustVisit}
                onChange={(event) => setMustVisit(event.target.value)}
              />
            </Field>
            <Field label='Exclude reference places (comma separated)'>
              <Input
                className={inputClass}
                placeholder='Queenstown, Milford Sound'
                value={excluded}
                onChange={(event) => setExcluded(event.target.value)}
              />
              <p className='mt-1 text-xs text-muted-foreground'>
                Must-visit and exclude checks match the New Zealand reference
                catalog, not activity types.
              </p>
            </Field>
            <div className='sm:col-span-2'>
              <label className={fieldLabel} htmlFor='requirements'>
                Additional requirements
              </label>
              <Textarea
                id='requirements'
                rows={3}
                value={form.additional_requirements}
                onChange={(event) =>
                  set('additional_requirements', event.target.value)
                }
                placeholder='Accessibility, meal preferences, or other details'
              />
              <p className='mt-1 text-xs text-muted-foreground'>
                Saved as context; the fixture planner does not parse this text
                into constraints.
              </p>
            </div>
          </CardContent>
        </Card>
      </div>
      <aside className='space-y-4 xl:sticky xl:top-20 xl:self-start'>
        <Card>
          <CardHeader>
            <CardTitle>Before planning</CardTitle>
            <CardDescription>VoyageMind local fixture mode</CardDescription>
          </CardHeader>
          <CardContent className='space-y-4 text-sm'>
            <InfoLine label='Model' value='Fixture Model · deterministic' />
            <InfoLine
              label='Travel data'
              value='Static references + optional live route/weather'
            />
            <InfoLine label='Budget' value='No paid API calls' />
            <div className='rounded-lg bg-muted/60 p-3 text-xs leading-5 text-muted-foreground'>
              Missing origin, destination, or dates will return a clarification
              state. Named city coordinates come from Wikidata CC0. Route times
              use OSRM only when opted in and enabled; prices and place
              estimates remain illustrative.
            </div>
            <Button type='submit' className='w-full' disabled={save.isPending}>
              <Play />{' '}
              {save.isPending ? 'Starting…' : 'Save and start planning'}
            </Button>
            <Button
              type='button'
              variant='outline'
              className='w-full'
              disabled={save.isPending}
              onClick={() => save.mutate({ plan: false })}
            >
              Save as draft
            </Button>
          </CardContent>
        </Card>
        <p className='px-1 text-xs text-muted-foreground'>
          Confirmed preferences and inferred assumptions are tracked separately
          from one-trip constraints.
        </p>
      </aside>
    </form>
  )
}

function Field({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  const controlId = useId()
  const elements = Children.toArray(children)
  const controlIndex = elements.findIndex(isValidElement)
  return (
    <div>
      <label className={fieldLabel} htmlFor={controlId}>
        {label}
      </label>
      {elements.map((element, index) =>
        index === controlIndex && isValidElement(element)
          ? cloneElement(element as React.ReactElement<{ id?: string }>, {
              id: controlId,
            })
          : element
      )}
    </div>
  )
}

function InfoLine({ label, value }: { label: string; value: string }) {
  return (
    <div className='flex items-start justify-between gap-4 border-b pb-3 last:border-0 last:pb-0'>
      <span className='text-muted-foreground'>{label}</span>
      <span className='text-right font-medium'>{value}</span>
    </div>
  )
}

export function NewTripPage({ demo }: { demo?: string }) {
  const initialRequest = useMemo(() => createDemoTripRequest(demo), [demo])
  return (
    <PageFrame
      title='New trip'
      description='Turn a travel goal into a verifiable request'
    >
      {demo && initialRequest && (
        <div className='rounded-lg border border-primary/30 bg-primary/5 p-3 text-sm'>
          <span className='font-medium'>Demo template loaded.</span> Review
          every constraint, then choose whether to save and run the local
          fixture planner. No model provider is called.
        </div>
      )}
      <TripForm
        key={demo ?? 'blank'}
        initialRequest={initialRequest}
        applyStoredPreferences={!initialRequest || demo === 'personalized'}
        onSaved={(trip, plan) => {
          window.location.assign(
            `/trips/${trip.id}${plan ? '?workspace=1' : ''}`
          )
        }}
      />
    </PageFrame>
  )
}

export function TripsPage() {
  const [search, setSearch] = useState('')
  const [showArchived, setShowArchived] = useState(false)
  const query = useQuery({
    queryKey: ['trips', search, showArchived],
    queryFn: () =>
      api.trips(
        `?search=${encodeURIComponent(search)}&archived=${showArchived}`
      ),
  })
  const client = useQueryClient()
  const archive = useMutation({
    mutationFn: ({ id, archived }: { id: string; archived: boolean }) =>
      api.archiveTrip(id, archived),
    onSuccess: (_trip, variables) => {
      toast.success(variables.archived ? 'Trip archived.' : 'Trip restored.')
      void client.invalidateQueries({ queryKey: ['trips'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteTrip(id),
    onSuccess: () => {
      toast.success('Trip deleted.')
      void client.invalidateQueries({ queryKey: ['trips'] })
    },
    onError: (error) => toast.error(error.message),
  })
  return (
    <PageFrame
      title='My trips'
      description='Search, revise, archive, and remove saved requests'
      action={
        <Button asChild>
          <Link to='/new-trip' search={{ demo: undefined }}>
            <Plus /> New trip
          </Link>
        </Button>
      }
    >
      <div className='flex flex-col gap-3 sm:flex-row sm:items-center'>
        <div className='relative max-w-md flex-1'>
          <Search className='absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground' />
          <Input
            className='pl-9'
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder='Search trips'
            aria-label='Search trips'
          />
        </div>
        <label className='flex items-center gap-2 text-sm text-muted-foreground'>
          <input
            type='checkbox'
            checked={showArchived}
            onChange={(event) => setShowArchived(event.target.checked)}
          />{' '}
          Show archived
        </label>
        <span className='text-sm text-muted-foreground'>
          {query.data?.total ?? 0} trips
        </span>
      </div>
      {query.isPending ? (
        <LoadingCard label='Loading saved trips…' />
      ) : query.error ? (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      ) : query.data.items.length === 0 ? (
        <EmptyState
          title={search ? 'No matching trips' : 'No trips saved yet'}
          detail={
            search
              ? 'Try a different search term.'
              : 'Create a trip to save its constraints and planning history in PostgreSQL.'
          }
          action={
            !search && (
              <Button asChild>
                <Link to='/new-trip' search={{ demo: undefined }}>
                  Create your first trip
                </Link>
              </Button>
            )
          }
        />
      ) : (
        <div className='space-y-3'>
          {query.data.items.map((trip) => (
            <TripRow
              key={trip.id}
              trip={trip}
              trailing={
                <>
                  {
                    <Button
                      size='sm'
                      variant='ghost'
                      onClick={() =>
                        archive.mutate({
                          id: trip.id,
                          archived: !trip.archived,
                        })
                      }
                      disabled={archive.isPending}
                    >
                      {trip.archived ? <RefreshCw /> : <Archive />}{' '}
                      {trip.archived ? 'Restore' : 'Archive'}
                    </Button>
                  }
                  <Button
                    size='sm'
                    variant='ghost'
                    className='text-destructive hover:text-destructive'
                    onClick={() => {
                      if (
                        window.confirm(
                          `Delete “${trip.title}” and its saved history? This cannot be undone.`
                        )
                      )
                        remove.mutate(trip.id)
                    }}
                    disabled={remove.isPending}
                  >
                    <Trash2 /> Delete
                  </Button>
                </>
              }
            />
          ))}
        </div>
      )}
    </PageFrame>
  )
}

const eventTypes = [
  'run.queued',
  'run.started',
  'run.cancelled',
  'run.failed',
  'run.completed',
  'run.finished',
  'run.resuming',
  'graph.completed',
  'graph.failed',
  'graph.cancelled',
  'agent.step',
  'tool.call',
  'clarification.required',
  'candidate.created',
  'solver.completed',
  'solver.infeasible',
  'validation.completed',
  'replanning.started',
  'reflection.started',
  'reflection.completed',
  'reflection.failed',
  'cancel.requested',
]

function useRunEvents(run: AgentRun | undefined) {
  const runId = run?.id
  const tripId = run?.trip_id
  const attempt = run?.execution_attempt
  const [eventState, setEventState] = useState<{
    runId: string | undefined
    events: AgentEvent[]
  }>({ runId: undefined, events: [] })
  const events = eventState.runId === runId ? eventState.events : []
  const client = useQueryClient()
  useEffect(() => {
    if (!runId || !tripId) return
    const source = new EventSource(`/api/runs/${runId}/events?after=0`)
    const refresh = () => {
      for (const queryKey of [
        ['trip', tripId],
        ['revisions', tripId],
        ['run-detail', runId],
        ['trips'],
        ['runs'],
        ['overview'],
      ])
        void client.invalidateQueries({ queryKey })
    }
    source.onerror = () => {
      const current = client
        .getQueryData<{ items: AgentRun[] }>(['runs', tripId])
        ?.items.find((item) => item.id === runId)
      if (current && terminalRunStatuses.has(current.status)) source.close()
      else refresh()
    }
    const handlers = eventTypes.map((type) => {
      const handler = (event: Event) => {
        const message = event as MessageEvent<string>
        try {
          const data = JSON.parse(message.data) as AgentEvent
          setEventState((current) => {
            const currentEvents = current.runId === runId ? current.events : []
            return currentEvents.some((item) => item.id === data.id)
              ? current
              : { runId, events: mergeRunEvents(currentEvents, [data]) }
          })
          if (
            [
              'run.finished',
              'run.completed',
              'run.failed',
              'run.cancelled',
            ].includes(type)
          )
            refresh()
        } catch {
          // Invalid event frames are ignored; EventSource reconnects using Last-Event-ID.
        }
      }
      source.addEventListener(type, handler)
      return [type, handler] as const
    })
    return () => {
      for (const [type, handler] of handlers)
        source.removeEventListener(type, handler)
      source.close()
    }
  }, [runId, tripId, attempt, client])
  return events
}

function TripRunPanel({
  run,
  onStart,
}: {
  run?: AgentRun
  onStart: () => void
}) {
  const client = useQueryClient()
  const events = useRunEvents(run)
  const cancel = useMutation({
    mutationFn: () => api.cancelRun(run!.id),
    onSuccess: () => {
      toast.success('Cancellation requested.')
      void client.invalidateQueries({ queryKey: ['runs'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const resume = useMutation({
    mutationFn: () => api.resumeRun(run!.id),
    onSuccess: () => {
      toast.success('Resuming from the saved graph checkpoint.')
      void client.invalidateQueries({ queryKey: ['runs'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const storedRun = useQuery({
    queryKey: ['run-detail', run?.id],
    queryFn: () => api.run(run!.id),
    enabled: Boolean(run),
    refetchInterval: run && !terminalRunStatuses.has(run.status) ? 2000 : false,
  })
  const displayEvents = mergeRunEvents(storedRun.data?.events ?? [], events)
  if (!run)
    return (
      <Card>
        <CardHeader>
          <CardTitle>Agent planning workspace</CardTitle>
          <CardDescription>
            Plan with the fixture agent to see actual tools and validation.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Button onClick={onStart}>
            <Play /> Start planning
          </Button>
        </CardContent>
      </Card>
    )
  return (
    <Card id='planning-workspace'>
      <CardHeader>
        <div className='flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between'>
          <div>
            <CardTitle>Agent planning workspace</CardTitle>
            <CardDescription className='mt-1'>
              Run {run.id.slice(0, 8)} · {run.strategy} · {run.model_provider} ·{' '}
              {run.model_name}
            </CardDescription>
          </div>
          <div className='flex items-center gap-2'>
            <StatusPill status={displayedRunStatus(run)} />
            {['queued', 'running'].includes(run.status) && (
              <Button
                size='sm'
                variant='outline'
                onClick={() => cancel.mutate()}
                disabled={cancel.isPending || run.cancel_requested}
              >
                <X /> Cancel
              </Button>
            )}
            {run.status === 'cancelled' && run.can_resume !== false && (
              <Button
                size='sm'
                onClick={() => resume.mutate()}
                disabled={resume.isPending}
              >
                <RefreshCw /> Resume
              </Button>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent className='space-y-5'>
        <div className='grid gap-3 sm:grid-cols-2 lg:grid-cols-3'>
          <InfoLine label='Trip revision' value={`#${run.trip_revision}`} />
          <InfoLine
            label='Tool calls'
            value={String(
              storedRun.data?.tool_calls?.length ?? run.tool_call_count
            )}
          />
          <InfoLine label='Latency' value={runLatency(run)} />
          <InfoLine
            label='Estimated model cost'
            value={
              run.estimated_cost_usd === null
                ? 'Not reported'
                : `USD ${run.estimated_cost_usd.toFixed(6)}`
            }
          />
          <InfoLine
            label='Reserved cost'
            value={`USD ${run.reserved_cost_usd.toFixed(6)}`}
          />
          <InfoLine
            label='Unknown cost held'
            value={`USD ${run.unknown_cost_usd.toFixed(6)}`}
          />
        </div>
        {run.fixture_mode && (
          <div className='rounded-md border border-blue-500/30 bg-blue-500/5 p-3 text-xs text-muted-foreground'>
            Fixture Model is deterministic and makes no paid model request.
            Token counts and estimated API cost are not available for fixture
            runs.
          </div>
        )}
        {isLiveModelProvider(run.model_provider) && (
          <div className='rounded-md border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-muted-foreground'>
            Cost figures are local estimates based on recorded token usage and
            the configured price version. Unknown usage remains held against the
            cap. Provider confirmed billing is not available here. Run cost
            status: {run.cost_status}
            {run.budget_cap_exceeded
              ? ' · the estimate or unknown hold has exceeded the configured cap'
              : ''}
            .
          </div>
        )}
        {run.recovery_status === 'requeued' && run.status === 'completed' && (
          <p className='text-sm text-muted-foreground' role='status'>
            Recovered from the queue and completed.
          </p>
        )}
        {hasUnconfirmedUsage(run) && (
          <p
            className='text-sm text-amber-700 dark:text-amber-300'
            role='status'
          >
            An earlier provider request needs usage reconciliation. Its budget
            hold is preserved.
          </p>
        )}
        {run.failure_reason && (
          <div className='rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive'>
            Failure: {run.failure_reason}
          </div>
        )}
        {run.strategy === 'REFLECTION' && (
          <div className='rounded-lg border p-3'>
            <p className='text-sm font-medium'>
              Validator-guided revisions ·{' '}
              {storedRun.data?.final_result?.reflection_history?.length ?? 0}
            </p>
            {storedRun.data?.final_result?.reflection_history?.length ? (
              <ol className='mt-2 space-y-2'>
                {storedRun.data.final_result.reflection_history.map((item) => (
                  <li
                    key={item.round}
                    className='rounded-md bg-muted/50 p-3 text-xs'
                  >
                    <p className='font-medium'>
                      Round {item.round} · {item.status}
                    </p>
                    <p className='mt-1 text-muted-foreground'>
                      Failed checks:{' '}
                      {item.failed_checks
                        .map((check) => check.name ?? 'unknown')
                        .join(', ') || 'none'}
                    </p>
                    <p className='mt-1 text-muted-foreground'>
                      Candidate set: {item.candidate_city_ids_before.length} →{' '}
                      {item.candidate_city_ids_after.length}
                    </p>
                    {item.error_type && (
                      <p className='mt-1 text-destructive'>
                        Revision error: {item.error_type}
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            ) : (
              <p className='mt-1 text-xs text-muted-foreground'>
                The validator has not requested a revision, or this run has not
                reached validation yet.
              </p>
            )}
          </div>
        )}
        {run.strategy === 'REFLECTION' && (
          <div className='rounded-lg border p-3'>
            <p className='text-sm font-medium'>
              Preserved candidate validations ·{' '}
              {storedRun.data?.final_result?.candidate_history?.length ?? 0}
            </p>
            {storedRun.data?.final_result?.candidate_history?.length ? (
              <ol className='mt-2 space-y-2'>
                {storedRun.data.final_result.candidate_history.map((item) => (
                  <li
                    key={item.candidate_index}
                    className='rounded-md bg-muted/50 p-3 text-xs'
                  >
                    <p className='font-medium'>
                      Candidate {item.candidate_index + 1} ·{' '}
                      {item.valid ? 'Passed' : 'Rejected'}
                    </p>
                    <p className='mt-1 text-muted-foreground'>
                      Cities: {item.candidate_city_ids.join(', ') || 'none'} ·{' '}
                      {item.itinerary.days.length} day(s)
                    </p>
                    <p className='mt-1 text-muted-foreground'>
                      Failed checks:{' '}
                      {item.validation_results
                        .filter((check) => !check.passed)
                        .map((check) => check.name)
                        .join(', ') || 'none'}
                    </p>
                  </li>
                ))}
              </ol>
            ) : (
              <p className='mt-1 text-xs text-muted-foreground'>
                Candidate and validator results will be recorded after
                validation.
              </p>
            )}
          </div>
        )}
        {run.strategy.startsWith('MULTI_AGENT_') && (
          <div className='rounded-lg border p-3'>
            <p className='text-sm font-medium'>
              Specialist workers ·{' '}
              {storedRun.data?.final_result?.worker_results?.length ?? 0}
            </p>
            <p className='mt-1 text-xs text-muted-foreground'>
              {storedRun.data?.final_result?.agent_call_count ?? 0} bounded
              agent calls ·{' '}
              {storedRun.data?.final_result?.supervisor_turn_count ?? 0}{' '}
              supervisor turns ·{' '}
              {storedRun.data?.final_result?.worker_assembly?.source_count ?? 0}{' '}
              assembled sources
            </p>
            {storedRun.data?.final_result?.worker_results?.length ? (
              <ul className='mt-3 space-y-2'>
                {storedRun.data.final_result.worker_results.map(
                  (worker, index) => (
                    <li
                      key={`${worker.role}-${index}`}
                      className='rounded-md bg-muted/50 p-3 text-xs'
                    >
                      <div className='flex items-center justify-between gap-3'>
                        <span className='font-medium'>
                          {worker.role.replaceAll('_', ' ')}
                        </span>
                        <StatusPill status={worker.status} />
                      </div>
                      <p className='mt-1 text-muted-foreground'>
                        Attempts: {worker.attempt_count ?? 0} · Candidate
                        cities: {worker.candidate_cities?.join(', ') || 'none'}
                      </p>
                      {worker.error && (
                        <p className='mt-1 text-destructive'>{worker.error}</p>
                      )}
                    </li>
                  )
                )}
              </ul>
            ) : (
              <p className='mt-2 text-xs text-muted-foreground'>
                Worker results will be saved as each graph stage completes.
              </p>
            )}
          </div>
        )}
        <section>
          <div className='mb-3 flex items-center justify-between'>
            <h3 className='text-sm font-semibold'>Live events</h3>
            <span className='text-xs text-muted-foreground'>
              {events.length
                ? 'Connected to persisted SSE'
                : run.status === 'running'
                  ? 'Connecting to SSE…'
                  : 'Persisted event stream'}
            </span>
          </div>
          {displayEvents.length === 0 ? (
            <p className={muted}>
              Events appear here as the backend records them.
            </p>
          ) : (
            <ol className='max-h-80 space-y-2 overflow-y-auto pr-1'>
              {displayEvents.map((event) => (
                <li key={event.id} className='flex gap-3 rounded-md border p-3'>
                  <span className='min-w-8 pt-0.5 text-right font-mono text-xs text-muted-foreground'>
                    #{event.id}
                  </span>
                  <div className='min-w-0 flex-1'>
                    <div className='flex flex-wrap items-center gap-2'>
                      <span className='text-xs font-semibold'>
                        {event.type}
                      </span>
                      <span className='text-xs text-muted-foreground'>
                        · {event.node}
                      </span>
                      <time className='ml-auto text-xs text-muted-foreground'>
                        {new Date(event.created_at).toLocaleTimeString()}
                      </time>
                    </div>
                    <p className='mt-1 text-sm'>{event.message}</p>
                    {[
                      'tool.call',
                      'reflection.completed',
                      'reflection.failed',
                    ].includes(event.type) && (
                      <pre className='mt-2 max-h-28 overflow-auto rounded bg-muted p-2 text-xs whitespace-pre-wrap text-muted-foreground'>
                        {JSON.stringify(event.data, null, 2)}
                      </pre>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          )}
        </section>
        <details className='rounded-lg border p-3'>
          <summary className='cursor-pointer text-sm font-medium'>
            Auditable tool calls ({storedRun.data?.tool_calls?.length ?? 0})
          </summary>
          <div className='mt-3 space-y-2'>
            {storedRun.data?.tool_calls?.length ? (
              storedRun.data.tool_calls.map((call, index) => (
                <div
                  key={`${call.name}-${index}`}
                  className='rounded-md bg-muted/50 p-3'
                >
                  <div className='flex flex-wrap items-center gap-2'>
                    <span className='font-mono text-xs font-semibold'>
                      {call.name}
                    </span>
                    <StatusPill status={call.status} />
                    <span className='text-xs text-muted-foreground'>
                      {call.duration_ms} ms · {call.data_mode}
                    </span>
                  </div>
                  <p className='mt-2 text-xs text-muted-foreground'>
                    {call.output_summary}
                  </p>
                  <p className='mt-1 text-[11px] break-all text-muted-foreground'>
                    Source: {call.source?.title} · {call.source?.license}
                  </p>
                </div>
              ))
            ) : (
              <p className={muted}>
                No tool calls have been persisted for this run.
              </p>
            )}
          </div>
        </details>
        {isLiveModelProvider(run.model_provider) && (
          <details className='rounded-lg border p-3'>
            <summary className='cursor-pointer text-sm font-medium'>
              Model call ledger ({storedRun.data?.model_calls?.length ?? 0})
            </summary>
            <div className='mt-3 space-y-2'>
              {storedRun.data?.model_calls?.length ? (
                storedRun.data.model_calls.map((call) => (
                  <div key={call.id} className='rounded-md bg-muted/50 p-3'>
                    <div className='flex flex-wrap items-center gap-2'>
                      <span className='font-mono text-xs font-semibold'>
                        {call.kind}
                      </span>
                      <StatusPill status={call.status} />
                      <span className='text-xs text-muted-foreground'>
                        {call.model_name} · pricing {call.pricing_version}
                      </span>
                    </div>
                    <p className='mt-2 text-xs text-muted-foreground'>
                      Reservation USD {call.reserved_cost_usd.toFixed(6)} ·
                      usage {call.input_tokens ?? 'unknown'} in /{' '}
                      {call.output_tokens ?? 'unknown'} out · estimated USD{' '}
                      {call.estimated_cost_usd?.toFixed(6) ?? 'unknown'}
                      {call.failure_type ? ` · ${call.failure_type}` : ''}
                    </p>
                  </div>
                ))
              ) : (
                <p className={muted}>No live model calls have been recorded.</p>
              )}
            </div>
          </details>
        )}
      </CardContent>
    </Card>
  )
}

function ItineraryView({ itinerary }: { itinerary: Itinerary }) {
  const [selectedDay, setSelectedDay] = useState<number | null>(null)
  const { resolvedTheme } = useTheme()
  const days = selectedDay
    ? itinerary.days.filter((day) => day.day === selectedDay)
    : itinerary.days
  return (
    <div className='space-y-6'>
      <div className='grid gap-4 xl:grid-cols-[1.1fr_0.9fr]'>
        <Card>
          <CardHeader>
            <CardTitle>Route map</CardTitle>
            <CardDescription>
              Map and timeline share the same persisted GeoJSON and itinerary.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Suspense fallback={<LoadingCard label='Loading offline map…' />}>
              <ItineraryMap
                itinerary={itinerary}
                selectedDay={selectedDay}
                dark={resolvedTheme === 'dark'}
                onSelectDay={setSelectedDay}
              />
            </Suspense>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Budget breakdown</CardTitle>
            <CardDescription>
              Illustrative estimates only · {itinerary.currency}
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-3'>
            <div className='flex items-end justify-between border-b pb-3'>
              <div>
                <p className='text-sm text-muted-foreground'>Trip estimate</p>
                <p className='text-2xl font-semibold'>
                  {money(itinerary.total_budget_minor, itinerary.currency)}
                </p>
              </div>
              <span className='text-xs text-muted-foreground'>
                {itinerary.days.length} days
              </span>
            </div>
            {itinerary.days.map((day) => (
              <div
                key={day.day}
                className='flex items-center justify-between gap-3 text-sm'
              >
                <div className='min-w-0'>
                  <p className='font-medium'>
                    Day {day.day} · {day.city}
                  </p>
                  <p className='text-xs text-muted-foreground'>
                    {day.driving_minutes} min{' '}
                    {day.route_data_mode === 'LIVE_READ_ONLY_DATA'
                      ? 'OSRM routed estimate'
                      : 'simulated driving'}
                  </p>
                </div>
                <span className='shrink-0 font-medium'>
                  {money(day.estimated_budget_minor, itinerary.currency)}
                </span>
              </div>
            ))}
            <p className='border-t pt-3 text-xs leading-5 text-muted-foreground'>
              Lodging, activity and price estimates are synthetic. Opt-in OSRM
              road time and distance are provider estimates, not live traffic or
              driving guarantees. No live inventory or availability is queried.
            </p>
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Accommodation estimates</CardTitle>
          <CardDescription>
            One synthetic central stay estimate per planned overnight stop; not
            inventory or availability.
          </CardDescription>
        </CardHeader>
        <CardContent className='grid gap-3 sm:grid-cols-2 xl:grid-cols-3'>
          {itinerary.days
            .filter((day) => day.accommodation)
            .map((day) => (
              <div key={day.day} className='rounded-lg border p-4'>
                <div className='flex items-center justify-between gap-2'>
                  <p className='font-medium'>Night after Day {day.day}</p>
                  <span className='text-xs text-muted-foreground'>
                    {day.accommodation?.data_mode}
                  </span>
                </div>
                <p className='mt-2 text-sm'>
                  {day.accommodation?.name} · {day.accommodation?.city}
                </p>
                <p className='mt-1 text-xs text-muted-foreground'>
                  {money(
                    day.accommodation?.nightly_cost_minor ?? 0,
                    itinerary.currency
                  )}{' '}
                  per night · {day.accommodation?.source.license}
                </p>
              </div>
            ))}
          {itinerary.days.every((day) => !day.accommodation) && (
            <p className={muted}>No overnight stays in this itinerary.</p>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <div className='flex flex-wrap items-center justify-between gap-2'>
            <div>
              <CardTitle>Daily itinerary</CardTitle>
              <CardDescription>{itinerary.summary}</CardDescription>
            </div>
            <select
              className='h-9 rounded-md border border-input bg-background px-3 text-sm'
              value={selectedDay ?? ''}
              onChange={(event) =>
                setSelectedDay(
                  event.target.value ? Number(event.target.value) : null
                )
              }
              aria-label='Filter itinerary by day'
            >
              <option value=''>All days</option>
              {itinerary.days.map((day) => (
                <option value={day.day} key={day.day}>
                  Day {day.day}
                </option>
              ))}
            </select>
          </div>
        </CardHeader>
        <CardContent className='space-y-4'>
          {days.map((day) => (
            <article
              key={day.day}
              className='grid gap-4 rounded-xl border p-4 sm:grid-cols-[120px_1fr]'
            >
              <div>
                <p className='font-semibold'>Day {day.day}</p>
                <p className='mt-1 text-xs text-muted-foreground'>
                  {formatDate(day.date)}
                </p>
                <p className='mt-3 text-xs text-muted-foreground'>{day.city}</p>
              </div>
              <div className='relative space-y-3 border-l pl-5'>
                {day.activities.map((activity, index) => (
                  <div
                    className='relative rounded-lg bg-muted/40 p-3'
                    key={`${day.day}-${index}`}
                  >
                    <span className='absolute top-4 -left-[1.58rem] size-2.5 rounded-full border-2 border-background bg-primary' />
                    <div className='flex flex-wrap items-center justify-between gap-2'>
                      <p className='font-medium'>{activity.title}</p>
                      <span className='text-xs text-muted-foreground'>
                        {activity.start_time} · {activity.duration_minutes} min
                      </span>
                    </div>
                    <p className='mt-1 text-sm text-muted-foreground'>
                      {activity.description}
                    </p>
                    <p className='mt-2 text-xs text-muted-foreground'>
                      Activity estimate{' '}
                      {money(activity.estimated_cost_minor, itinerary.currency)}{' '}
                      · {activity.data_mode}
                    </p>
                  </div>
                ))}
                <div className='flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground'>
                  <span>
                    <Clock3 className='mr-1 inline size-3.5' />
                    {day.travel_minutes} min travel
                  </span>
                  <span>
                    {day.weather_risk_status === 'UNKNOWN'
                      ? 'Weather risk · UNKNOWN'
                      : day.weather_risk_status === 'HIGH'
                        ? `High rain risk · ${day.precipitation_probability_percent}% · ${day.weather_timezone ?? 'local time'}`
                        : `Rain chance · ${day.precipitation_probability_percent}% · ${day.weather_timezone ?? 'local time'}`}
                  </span>
                  <span>
                    {(day.driving_distance_m / 1000).toFixed(0)} km{' '}
                    {day.route_data_mode === 'LIVE_READ_ONLY_DATA'
                      ? 'routed road distance'
                      : 'simulated route distance'}
                  </span>
                  <span>
                    Route network ·{' '}
                    {(day.route_availability_status ?? 'UNVERIFIED').replaceAll(
                      '_',
                      ' '
                    )}
                  </span>
                  <span className='font-medium text-foreground'>
                    {money(day.estimated_budget_minor, itinerary.currency)} day
                    estimate
                  </span>
                </div>
              </div>
            </article>
          ))}
        </CardContent>
      </Card>
      {itinerary.external_observations?.length ? (
        <div className='space-y-3'>
          <div className='rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-sm'>
            <p className='font-medium'>Live provider evidence</p>
            <p className='mt-1 text-xs leading-5 text-muted-foreground'>
              Fresh route matrices and local-date forecasts affect the
              deterministic solver only when marked SOLVER_INPUT. Selected route
              geometry is map evidence only. Road times exclude live traffic and
              closures; missing or stale weather remains UNKNOWN.
            </p>
          </div>
          {itinerary.external_observations.map((item, index) => (
            <Card key={`${item.purpose}-${index}`}>
              <CardHeader>
                <CardTitle>
                  {item.purpose === 'weather'
                    ? 'Local-date city weather forecasts'
                    : item.subject.scope === 'selected_itinerary_road_geometry'
                      ? 'Selected road geometry'
                      : 'Candidate road-route matrix'}
                </CardTitle>
                <CardDescription>
                  {item.status.replaceAll('_', ' ')} · solver effect{' '}
                  {item.solver_effect} ·{' '}
                  {Object.values(item.subject).filter(Boolean).join(' → ')}
                </CardDescription>
              </CardHeader>
              <CardContent className='space-y-2'>
                {item.note && (
                  <p className='text-xs text-muted-foreground'>{item.note}</p>
                )}
                {item.observation ? (
                  <ProviderObservationCard
                    title={item.observation.source_title}
                    observation={item.observation}
                  />
                ) : (
                  <p className='text-sm text-muted-foreground'>
                    No provider request was made for this item.
                  </p>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      ) : null}
      <div className='grid gap-4 lg:grid-cols-2'>
        {itinerary.solver_outcome && (
          <Card>
            <CardHeader>
              <CardTitle>Solver search</CardTitle>
              <CardDescription>
                Solver optimality describes the configured model, not live
                travel availability.
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-2'>
              <p className='font-mono text-sm'>
                {itinerary.solver_status ?? itinerary.solver_outcome}
              </p>
              <p className='text-xs text-muted-foreground'>
                OR-Tools outcome · {itinerary.solver_outcome}
              </p>
            </CardContent>
          </Card>
        )}
        {itinerary.model_feasibility_status && (
          <Card>
            <CardHeader>
              <CardTitle>Model feasibility</CardTitle>
              <CardDescription>
                Independent checks against the modeled itinerary constraints.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <span className='rounded border px-2 py-1 font-mono text-sm'>
                {itinerary.model_feasibility_status}
              </span>
            </CardContent>
          </Card>
        )}
        {itinerary.real_world_feasibility_status && (
          <Card>
            <CardHeader>
              <CardTitle>Real-world feasibility</CardTitle>
              <CardDescription>
                Travel schedules, provider inventory and real routes require
                live evidence.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <span className='rounded border px-2 py-1 font-mono text-sm'>
                {itinerary.real_world_feasibility_status}
              </span>
            </CardContent>
          </Card>
        )}
        {itinerary.constraint_assessments?.length ? (
          <Card>
            <CardHeader>
              <CardTitle>Constraint evidence</CardTitle>
              <CardDescription>
                Unknown or unavailable evidence stays explicit.
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-2'>
              {itinerary.constraint_assessments.map((assessment) => (
                <div
                  className='flex flex-wrap items-start justify-between gap-3 rounded-md border p-3'
                  key={assessment.name}
                >
                  <div>
                    <p className='text-sm font-medium'>
                      {assessment.name.replaceAll('_', ' ')}
                    </p>
                    <p className='mt-1 text-xs text-muted-foreground'>
                      {assessment.detail}
                    </p>
                  </div>
                  <span className='rounded border px-2 py-1 font-mono text-[10px] tracking-wide'>
                    {assessment.status}
                  </span>
                </div>
              ))}
            </CardContent>
          </Card>
        ) : null}
        <Card>
          <CardHeader>
            <CardTitle>Constraint checks</CardTitle>
            <CardDescription>
              Independent validation results returned by the backend
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-2'>
            {itinerary.constraint_checks.map((check) => (
              <div
                className='flex gap-3 rounded-md border p-3'
                key={check.name}
              >
                <span
                  className={`mt-0.5 flex size-5 items-center justify-center rounded-full ${check.passed ? 'bg-emerald-500/10 text-emerald-600' : 'bg-destructive/10 text-destructive'}`}
                >
                  {check.passed ? (
                    <Check className='size-3.5' />
                  ) : (
                    <X className='size-3.5' />
                  )}
                </span>
                <div>
                  <p className='text-sm font-medium'>
                    {check.name.replaceAll('_', ' ')}
                  </p>
                  <p className='mt-1 text-xs text-muted-foreground'>
                    {check.detail}
                  </p>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Sources and assumptions</CardTitle>
            <CardDescription>Provenance and known limits</CardDescription>
          </CardHeader>
          <CardContent className='space-y-4'>
            <section>
              <h3 className='mb-2 text-sm font-medium'>Sources</h3>
              {itinerary.sources.map((source) => (
                <p
                  key={source.uri}
                  className='text-xs break-all text-muted-foreground'
                >
                  <a
                    className='underline'
                    href={source.uri}
                    target='_blank'
                    rel='noreferrer'
                  >
                    {source.title}
                    <ExternalLink className='ml-1 inline size-3' />
                  </a>{' '}
                  · {source.license} · Retrieved{' '}
                  {formatDate(source.retrieved_at)}
                </p>
              ))}
            </section>
            <section>
              <h3 className='mb-2 text-sm font-medium'>Assumptions</h3>
              <ul className='list-disc space-y-1 pl-5 text-xs text-muted-foreground'>
                {[...itinerary.assumptions, ...itinerary.limitations].map(
                  (item, index) => (
                    <li key={index}>{item}</li>
                  )
                )}
              </ul>
            </section>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

export function TripDetailPage() {
  const { tripId } = useParams({ strict: false }) as { tripId?: string }
  const client = useQueryClient()
  const tripQuery = useQuery({
    queryKey: ['trip', tripId],
    queryFn: () => api.trip(tripId!),
    enabled: Boolean(tripId),
    refetchInterval: (query) =>
      query.state.status === 'error' || query.state.data?.status === 'planning'
        ? 2000
        : false,
  })
  const runsQuery = useQuery({
    queryKey: ['runs', tripId],
    queryFn: () => api.runs(`?trip_id=${tripId}`),
    enabled: Boolean(tripId),
    refetchInterval: (query) =>
      query.state.status === 'error' ||
      query.state.data?.items.some(
        (run) => !terminalRunStatuses.has(run.status)
      )
        ? 2000
        : false,
  })
  const run = runsQuery.data?.items.find(
    (item) =>
      item.execution_managed !== false || terminalRunStatuses.has(item.status)
  )
  const plan = useMutation({
    mutationFn: () => api.planTrip(tripId!),
    onSuccess: () => {
      toast.success('Planning run queued.')
      void client.invalidateQueries({ queryKey: ['runs', tripId] })
      void client.invalidateQueries({ queryKey: ['trip', tripId] })
    },
    onError: (error) => toast.error(error.message),
  })
  const replan = useMutation({
    mutationFn: (patch: Partial<TripRequest>) => api.replanTrip(tripId!, patch),
    onSuccess: () => {
      toast.success('New revision saved and planning restarted.')
      void client.invalidateQueries({ queryKey: ['runs', tripId] })
      void client.invalidateQueries({ queryKey: ['trip', tripId] })
    },
    onError: (error) => toast.error(error.message),
  })
  const [constraintDraft, setConstraintDraft] = useState<{
    revision: number
    budget: string
    maxDrive: string
  } | null>(null)
  const [disruption, setDisruption] = useState('')
  if (tripQuery.isPending)
    return (
      <PageFrame title='Trip workspace'>
        <LoadingCard label='Loading trip and planning history…' />
      </PageFrame>
    )
  if (tripQuery.error && !tripQuery.data)
    return (
      <PageFrame title='Trip workspace'>
        <ErrorNotice
          error={tripQuery.error}
          retry={() => void tripQuery.refetch()}
        />
      </PageFrame>
    )
  const trip = tripQuery.data!
  const draft =
    constraintDraft?.revision === trip.current_revision ? constraintDraft : null
  const budget =
    draft?.budget ??
    (trip.request.budget_total_minor
      ? String(trip.request.budget_total_minor / 100)
      : '')
  const maxDrive =
    draft?.maxDrive ??
    (trip.request.max_daily_driving_minutes === null
      ? ''
      : String(trip.request.max_daily_driving_minutes))
  const updateConstraintDraft = (field: 'budget' | 'maxDrive', value: string) =>
    setConstraintDraft((current) => ({
      revision: trip.current_revision,
      budget:
        field === 'budget'
          ? value
          : current?.revision === trip.current_revision
            ? current.budget
            : budget,
      maxDrive:
        field === 'maxDrive'
          ? value
          : current?.revision === trip.current_revision
            ? current.maxDrive
            : maxDrive,
    }))
  const currentRun =
    run && run.trip_revision === trip.current_revision ? run : undefined
  return (
    <PageFrame
      title={trip.title}
      description={`Trip ${trip.id.slice(0, 8)} · revision ${trip.current_revision}`}
      action={
        <>
          <Button variant='outline' asChild>
            <Link to='/trips'>
              <ArrowLeft /> Trips
            </Link>
          </Button>
          <Button
            onClick={() => plan.mutate()}
            disabled={
              plan.isPending ||
              Boolean(
                currentRun &&
                (!terminalRunStatuses.has(currentRun.status) ||
                  hasUnconfirmedUsage(currentRun))
              )
            }
          >
            <Play /> {plan.isPending ? 'Starting…' : 'Plan trip'}
          </Button>
        </>
      }
    >
      <div className='grid gap-4 md:grid-cols-3'>
        <Card className='md:col-span-2'>
          <CardHeader>
            <div className='flex flex-wrap items-center gap-2'>
              <CardTitle>
                {trip.request.origin || 'Origin needed'} →{' '}
                {trip.request.destination || 'Destination needed'}
              </CardTitle>
              <StatusPill status={trip.status} />
            </div>
            <CardDescription>
              {formatDate(trip.request.start_date)} to{' '}
              {formatDate(trip.request.end_date)} · {trip.request.travellers}{' '}
              traveller(s) · {trip.request.transportation}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <p className='text-sm leading-6'>{trip.request.goal}</p>
            <div className='mt-4 flex flex-wrap gap-2 text-xs'>
              {trip.request.budget_total_minor && (
                <span className='rounded-full bg-muted px-3 py-1'>
                  Budget{' '}
                  {money(
                    trip.request.budget_total_minor,
                    trip.request.currency
                  )}
                </span>
              )}
              {trip.request.max_daily_driving_minutes !== null && (
                <span className='rounded-full bg-muted px-3 py-1'>
                  Max driving {trip.request.max_daily_driving_minutes} min/day
                </span>
              )}
              {trip.request.must_visit.map((place) => (
                <span
                  className='rounded-full bg-emerald-500/10 px-3 py-1 text-emerald-700 dark:text-emerald-400'
                  key={place}
                >
                  Must visit · {place}
                </span>
              ))}
              {trip.request.excluded_places.map((place) => (
                <span
                  className='rounded-full bg-destructive/10 px-3 py-1 text-destructive'
                  key={place}
                >
                  Exclude · {place}
                </span>
              ))}
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Revise constraints</CardTitle>
            <CardDescription>
              Changing these creates a new trip revision.
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-3'>
            <Field label={`Budget (${trip.request.currency})`}>
              <Input
                className={inputClass}
                type='number'
                min={1}
                step='0.01'
                value={budget}
                onChange={(event) =>
                  updateConstraintDraft('budget', event.target.value)
                }
              />
            </Field>
            <Field label='Maximum daily driving (minutes)'>
              <Input
                className={inputClass}
                type='number'
                min={0}
                max={600}
                value={maxDrive}
                onChange={(event) =>
                  updateConstraintDraft('maxDrive', event.target.value)
                }
              />
            </Field>
            <Field label='Simulated disruption'>
              <Input
                className={inputClass}
                placeholder='Road closure, changed weather…'
                value={disruption}
                onChange={(event) => setDisruption(event.target.value)}
              />
            </Field>
            <Button
              className='w-full'
              variant='outline'
              disabled={replan.isPending}
              onClick={() =>
                replan.mutate({
                  budget_total_minor: budget
                    ? Math.round(Number(budget) * 100)
                    : null,
                  max_daily_driving_minutes: maxDrive ? Number(maxDrive) : null,
                  ...(disruption.trim()
                    ? {
                        additional_requirements:
                          `${trip.request.additional_requirements}\nSimulated disruption: ${disruption.trim()}`.trim(),
                      }
                    : {}),
                })
              }
            >
              <RefreshCw /> Save revision & replan
            </Button>
          </CardContent>
        </Card>
      </div>
      {(tripQuery.isRefetchError || runsQuery.isError) && (
        <p className='text-sm text-muted-foreground' role='status'>
          The API is temporarily unavailable. The last saved state is shown
          while the connection recovers.
        </p>
      )}
      <TripRunPanel run={currentRun} onStart={() => plan.mutate()} />
      {trip.itinerary ? (
        <ItineraryView itinerary={trip.itinerary} />
      ) : trip.status === 'needs_clarification' &&
        currentRun?.final_result?.missing_information?.length ? (
        <EmptyState
          title='More information needed'
          detail={`Please update this trip with: ${currentRun.final_result.missing_information.join(', ')}. Then start a new planning run.`}
          action={
            <Button onClick={() => replan.mutate({})}>
              Retry after updating
            </Button>
          }
        />
      ) : currentRun?.status === 'failed' ? (
        <EmptyState
          title={
            currentRun.recovery_status === 'timed_out'
              ? 'Planning timed out'
              : currentRun.recovery_status === 'interrupted'
                ? 'Planning was interrupted'
                : trip.status === 'infeasible'
                  ? 'No feasible plan'
                  : 'Planning failed'
          }
          detail={
            currentRun.failure_reason ?? 'No itinerary was saved for this run.'
          }
          action={
            hasUnconfirmedUsage(currentRun) ? undefined : (
              <Button onClick={() => plan.mutate()} disabled={plan.isPending}>
                <RefreshCw /> Start a new run
              </Button>
            )
          }
        />
      ) : !currentRun ? (
        <EmptyState
          title='Ready to plan'
          detail='The saved request is ready for the fixture agent, registered travel tools, and constraint solver.'
          action={
            <Button onClick={() => plan.mutate()}>
              <Play /> Start planning
            </Button>
          }
        />
      ) : null}
      <Card>
        <CardHeader>
          <CardTitle>Revision history</CardTitle>
          <CardDescription>
            Every plan run is tied to a trip revision.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <TripRevisionList
            tripId={trip.id}
            currentRevision={trip.current_revision}
          />
        </CardContent>
      </Card>
    </PageFrame>
  )
}

function TripRevisionList({
  tripId,
  currentRevision,
}: {
  tripId: string
  currentRevision: number
}) {
  const query = useQuery({
    queryKey: ['revisions', tripId],
    queryFn: () => api.revisions(tripId),
  })
  if (query.isPending) return <p className={muted}>Loading revisions…</p>
  if (query.error)
    return (
      <ErrorNotice error={query.error} retry={() => void query.refetch()} />
    )
  return (
    <div className='space-y-2'>
      {query.data.map((revision) => (
        <div
          key={revision.id}
          className='flex flex-col gap-2 rounded-md border p-3 sm:flex-row sm:items-center sm:justify-between'
        >
          <div>
            <p className='text-sm font-medium'>
              Revision {revision.revision_number}{' '}
              {revision.revision_number === currentRevision && (
                <span className='text-xs text-primary'>· current</span>
              )}
            </p>
            <p className='mt-1 text-xs text-muted-foreground'>
              {revision.reason} ·{' '}
              {revision.request.destination || 'destination missing'}
            </p>
          </div>
          <StatusPill status={revision.itinerary ? 'planned' : 'draft'} />
        </div>
      ))}
    </div>
  )
}

export function PlacesPage() {
  const [queryText, setQueryText] = useState('')
  const [savedFilter, setSavedFilter] = useState<
    'all' | 'PREFERRED' | 'EXCLUDED' | 'SAVED_ONLY'
  >('all')
  const places = useQuery({
    queryKey: ['places', queryText],
    queryFn: () =>
      api.places(queryText ? `?query=${encodeURIComponent(queryText)}` : ''),
  })
  const saved = useQuery({
    queryKey: ['saved-places'],
    queryFn: () => api.savedPlaces(),
  })
  const client = useQueryClient()
  const save = useMutation({
    mutationFn: ({
      place,
      preference_type,
    }: {
      place: Place
      preference_type: SavedPlace['preference_type']
    }) =>
      api.savePlace({
        city: place.city,
        tags: [place.category],
        preference_type,
      }),
    onSuccess: () => {
      toast.success('Place saved.')
      void client.invalidateQueries({ queryKey: ['saved-places'] })
      void client.invalidateQueries({ queryKey: ['overview'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteSavedPlace(id),
    onSuccess: () => {
      toast.success('Saved place removed.')
      void client.invalidateQueries({ queryKey: ['saved-places'] })
      void client.invalidateQueries({ queryKey: ['overview'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const savedRows =
    saved.data?.filter(
      (item) => savedFilter === 'all' || item.preference_type === savedFilter
    ) ?? []
  const savedIds = new Set(saved.data?.map((item) => item.place_id) ?? [])
  return (
    <PageFrame
      title='Saved places'
      description='Browse static NZ reference locations and manage explicit place preferences'
    >
      <div className='grid gap-6 xl:grid-cols-[1fr_0.95fr]'>
        <Card>
          <CardHeader>
            <CardTitle>NZ reference catalog</CardTitle>
            <CardDescription>
              CC0 Wikidata city points. No live venue search, opening hours, or
              availability.
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-4'>
            <div className='relative'>
              <Search className='absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground' />
              <Input
                className='pl-9'
                value={queryText}
                onChange={(event) => setQueryText(event.target.value)}
                placeholder='Search cities'
                aria-label='Search places'
              />
            </div>
            {places.isPending ? (
              <p className={muted}>Loading place catalog…</p>
            ) : places.error ? (
              <ErrorNotice
                error={places.error}
                retry={() => void places.refetch()}
              />
            ) : !places.data.length ? (
              <EmptyState
                title='No matching cities'
                detail='Try a different name.'
              />
            ) : (
              <div className='max-h-[660px] space-y-3 overflow-y-auto pr-1'>
                {places.data.map((place) => (
                  <article key={place.id} className='rounded-lg border p-4'>
                    <div className='flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between'>
                      <div className='min-w-0'>
                        <div className='flex flex-wrap items-center gap-2'>
                          <h3 className='font-medium'>{place.name}</h3>
                          <span className='rounded-full bg-muted px-2 py-0.5 text-xs'>
                            {place.data_mode}
                          </span>
                        </div>
                        <p className='mt-1 text-sm text-muted-foreground'>
                          {place.category} · {place.latitude.toFixed(4)},{' '}
                          {place.longitude.toFixed(4)}
                        </p>
                        <p className='mt-2 text-xs text-muted-foreground'>
                          {place.source.title} · {place.source.license} ·{' '}
                          <a
                            className='underline'
                            href={place.source.uri}
                            target='_blank'
                            rel='noreferrer'
                          >
                            Source
                          </a>
                        </p>
                      </div>
                      <div className='flex shrink-0 flex-wrap gap-2'>
                        {savedIds.has(place.id) ? (
                          <span className='flex h-9 items-center gap-1 rounded-md bg-muted px-3 text-xs'>
                            <Check className='size-3.5' /> Saved
                          </span>
                        ) : (
                          <>
                            <Button
                              size='sm'
                              variant='outline'
                              onClick={() =>
                                save.mutate({
                                  place,
                                  preference_type: 'SAVED_ONLY',
                                })
                              }
                              disabled={save.isPending}
                            >
                              <Bookmark /> Save
                            </Button>
                            <Button
                              size='sm'
                              onClick={() =>
                                save.mutate({
                                  place,
                                  preference_type: 'PREFERRED',
                                })
                              }
                              disabled={save.isPending}
                            >
                              Prefer
                            </Button>
                          </>
                        )}
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <div className='flex flex-wrap items-center justify-between gap-2'>
              <div>
                <CardTitle>Your collection</CardTitle>
                <CardDescription>
                  Adding a preference is explicit. Viewing a place does not
                  create memory.
                </CardDescription>
              </div>
              <select
                className='h-9 rounded-md border border-input bg-background px-2 text-xs'
                value={savedFilter}
                onChange={(event) =>
                  setSavedFilter(event.target.value as typeof savedFilter)
                }
                aria-label='Filter saved places'
              >
                <option value='all'>All types</option>
                <option value='PREFERRED'>Preferred</option>
                <option value='EXCLUDED'>Excluded</option>
                <option value='SAVED_ONLY'>Saved only</option>
              </select>
            </div>
          </CardHeader>
          <CardContent className='space-y-3'>
            {saved.isPending ? (
              <p className={muted}>Loading saved places…</p>
            ) : saved.error ? (
              <ErrorNotice
                error={saved.error}
                retry={() => void saved.refetch()}
              />
            ) : savedRows.length === 0 ? (
              <EmptyState
                title='No saved places here'
                detail='Save a city from the reference catalog or mark it preferred.'
              />
            ) : (
              savedRows.map((item) => (
                <div
                  key={item.id}
                  className='flex items-start justify-between gap-3 rounded-lg border p-4'
                >
                  <div className='min-w-0'>
                    <div className='flex flex-wrap items-center gap-2'>
                      <p className='font-medium'>{item.place.name}</p>
                      <StatusPill status={item.preference_type.toLowerCase()} />
                    </div>
                    <p className='mt-1 text-sm text-muted-foreground'>
                      {item.place.city} · {item.tags.join(', ') || 'No tags'}
                    </p>
                    <p className='mt-2 text-xs text-muted-foreground'>
                      {item.place.source.title} · {item.place.source.license}
                    </p>
                    <div className='mt-3 flex flex-wrap gap-2'>
                      {(['SAVED_ONLY', 'PREFERRED', 'EXCLUDED'] as const)
                        .filter((type) => type !== item.preference_type)
                        .map((type) => (
                          <Button
                            size='sm'
                            variant='outline'
                            key={type}
                            onClick={() =>
                              save.mutate({
                                place: item.place,
                                preference_type: type,
                              })
                            }
                          >
                            {type === 'PREFERRED'
                              ? 'Mark preferred'
                              : type === 'EXCLUDED'
                                ? 'Mark excluded'
                                : 'Save only'}
                          </Button>
                        ))}
                    </div>
                  </div>
                  <Button
                    size='icon'
                    variant='ghost'
                    aria-label={`Remove ${item.place.name}`}
                    onClick={() => remove.mutate(item.id)}
                  >
                    <Trash2 className='text-destructive' />
                  </Button>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </PageFrame>
  )
}

export function AgentActivityPage() {
  const [status, setStatus] = useState('')
  const runs = useQuery({
    queryKey: ['runs', status],
    queryFn: () =>
      api.runs(status ? `?status=${encodeURIComponent(status)}` : ''),
    refetchInterval: (query) =>
      query.state.status === 'error' ||
      query.state.data?.items.some(
        (run) => !terminalRunStatuses.has(run.status)
      )
        ? 2000
        : false,
  })
  const runtime = useQuery({
    queryKey: ['runtime-metrics'],
    queryFn: api.runtimeMetrics,
    refetchInterval: 5000,
  })
  const metrics = runtime.data
  const items = runs.data?.items ?? []
  return (
    <PageFrame
      title='Agent activity'
      description='Inspect persisted run state, tool calls, validation, and failures'
    >
      <Card>
        <CardHeader>
          <CardTitle>Execution</CardTitle>
        </CardHeader>
        <CardContent className='grid gap-3 sm:grid-cols-2 lg:grid-cols-4'>
          {runtime.isError ? (
            <p className={muted} role='status'>
              Runtime metrics are temporarily unavailable.
            </p>
          ) : metrics ? (
            <>
              <InfoLine label='Local worker' value={metrics.worker.state} />
              <InfoLine
                label='Planning slots'
                value={`${metrics.worker.planning_active} / ${metrics.worker.planning_slots} active`}
              />
              <InfoLine
                label='Evaluation slots'
                value={`${metrics.worker.evaluation_active} / ${metrics.worker.evaluation_slots} active`}
              />
              <InfoLine
                label='Queued work'
                value={`${metrics.planning.queued} planning · ${metrics.evaluation.queued} evaluation`}
              />
              <InfoLine
                label='Oldest planning request'
                value={
                  metrics.planning.oldest_queued_seconds === null
                    ? 'Queue empty'
                    : `${Math.ceil(metrics.planning.oldest_queued_seconds)} s`
                }
              />
              <InfoLine
                label='Planning timeouts'
                value={String(metrics.planning.timed_out)}
              />
              <InfoLine
                label='Interrupted plans'
                value={String(metrics.planning.interrupted)}
              />
              <InfoLine
                label='Unconfirmed model attempts'
                value={String(metrics.usage.unknown_attempts)}
              />
            </>
          ) : (
            <p className={muted}>Loading execution metrics…</p>
          )}
        </CardContent>
      </Card>
      <div className='grid gap-4 sm:grid-cols-2 xl:grid-cols-4'>
        <MetricCard label='Runs loaded' value={items.length} icon={Activity} />
        <MetricCard
          label='Completed'
          value={items.filter((item) => item.status === 'completed').length}
          icon={Check}
        />
        <MetricCard
          label='Fixture runs'
          value={items.filter((item) => item.fixture_mode).length}
          hint='No API token usage is reported'
          icon={Compass}
        />
        <MetricCard
          label='Failed'
          value={items.filter((item) => item.status === 'failed').length}
          icon={CircleAlert}
        />
      </div>
      <Card>
        <CardHeader>
          <div className='flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between'>
            <div>
              <CardTitle>Agent runs</CardTitle>
              <CardDescription>
                Run metadata from PostgreSQL; fixture token and cost fields
                remain empty.
              </CardDescription>
            </div>
            <select
              className='h-9 rounded-md border border-input bg-background px-3 text-sm'
              value={status}
              onChange={(event) => setStatus(event.target.value)}
              aria-label='Filter agent runs'
            >
              <option value=''>All statuses</option>
              {[
                'queued',
                'running',
                'completed',
                'failed',
                'cancelled',
                'awaiting_clarification',
              ].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </div>
        </CardHeader>
        <CardContent>
          {runs.isPending ? (
            <LoadingCard label='Loading run history…' />
          ) : runs.error ? (
            <ErrorNotice error={runs.error} retry={() => void runs.refetch()} />
          ) : items.length === 0 ? (
            <EmptyState
              title='No runs to inspect'
              detail='Start planning a saved trip to create a real agent run record.'
              action={
                <Button asChild>
                  <Link to='/new-trip' search={{ demo: undefined }}>
                    Create a trip
                  </Link>
                </Button>
              }
            />
          ) : (
            <div className='overflow-x-auto'>
              <table className='w-full min-w-[760px] text-left text-sm'>
                <thead className='border-b text-xs text-muted-foreground'>
                  <tr>
                    {[
                      'Trip / run',
                      'Strategy',
                      'Provider',
                      'Status',
                      'Tools',
                      'Latency',
                      'Tokens / cost',
                      'Validation',
                    ].map((column) => (
                      <th className='px-3 py-3 font-medium' key={column}>
                        {column}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {items.map((run) => (
                    <tr key={run.id} className='border-b last:border-0'>
                      <td className='px-3 py-3'>
                        <Link
                          className='font-medium hover:underline'
                          to='/trips/$tripId'
                          params={{ tripId: run.trip_id }}
                        >
                          Trip {run.trip_id.slice(0, 8)}{' '}
                          <ExternalLink className='ml-1 inline size-3' />
                        </Link>
                        <p className='mt-1 font-mono text-xs text-muted-foreground'>
                          {run.id.slice(0, 12)} · rev {run.trip_revision}
                        </p>
                      </td>
                      <td className='px-3 py-3'>{run.strategy}</td>
                      <td className='px-3 py-3'>
                        {run.model_provider}
                        <p className='text-xs text-muted-foreground'>
                          {run.model_name}
                        </p>
                      </td>
                      <td className='px-3 py-3'>
                        <StatusPill status={displayedRunStatus(run)} />
                      </td>
                      <td className='px-3 py-3'>{run.tool_call_count}</td>
                      <td className='px-3 py-3'>
                        {run.latency_ms === null ? '—' : `${run.latency_ms} ms`}
                      </td>
                      <td className='px-3 py-3'>
                        {run.input_tokens === null
                          ? 'n/a'
                          : `${run.input_tokens} in / ${run.output_tokens ?? 0} out`}
                        <p className='text-xs text-muted-foreground'>
                          {run.estimated_cost_usd === null
                            ? 'not reported'
                            : `$${run.estimated_cost_usd.toFixed(4)}`}
                        </p>
                      </td>
                      <td className='px-3 py-3'>
                        {run.validation.length
                          ? `${run.validation.filter((check) => check.passed).length}/${run.validation.length} passed`
                          : '—'}
                        {run.failure_reason && (
                          <p
                            className='max-w-48 truncate text-xs text-destructive'
                            title={run.failure_reason}
                          >
                            {run.failure_reason}
                          </p>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </PageFrame>
  )
}

const memorySuggestions = [
  [
    'preferred_currency',
    'NZD',
    'Preferred currency used as a suggested form value',
  ],
  [
    'preferred_transportation',
    'driving',
    'driving, public_transit, flight, or mixed',
  ],
  ['travel_style', 'balanced', 'A short descriptive style'],
  ['max_daily_driving_minutes', '240', 'Numeric minutes'],
  ['max_walking_distance_km', '5', 'Numeric kilometres'],
  [
    'accommodation_preference',
    'flexible',
    'A descriptive accommodation preference',
  ],
  [
    'preferred_destinations',
    'Queenstown, Wānaka',
    'Comma-separated city names',
  ],
  [
    'favourite_activities',
    'Museums, food, lakeside walks',
    'Comma-separated activity types',
  ],
] as const

const memorySources = [
  'EXPLICIT_USER_PREFERENCE',
  'SINGLE_TRIP_CONSTRAINT',
  'INFERRED_PREFERENCE',
  'CONFIRMED_LONG_TERM_MEMORY',
] as const

export function MemoryPage() {
  const query = useQuery({
    queryKey: ['preferences'],
    queryFn: api.preferences,
  })
  const client = useQueryClient()
  const [id, setId] = useState<string | null>(null)
  const [key, setKey] = useState('preferred_currency')
  const [value, setValue] = useState('NZD')
  const [sourceType, setSourceType] = useState<(typeof memorySources)[number]>(
    'CONFIRMED_LONG_TERM_MEMORY'
  )
  const [active, setActive] = useState(true)
  const save = useMutation({
    mutationFn: () =>
      api.savePreference({
        key,
        value: serializePreference(key, value),
        source_type: sourceType,
        active,
      }),
    onSuccess: () => {
      toast.success('Preference saved.')
      setId(null)
      void client.invalidateQueries({ queryKey: ['preferences'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const remove = useMutation({
    mutationFn: (preferenceId: string) => api.deletePreference(preferenceId),
    onSuccess: () => {
      toast.success('Preference deleted.')
      void client.invalidateQueries({ queryKey: ['preferences'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const toggle = useMutation({
    mutationFn: (item: Preference) =>
      api.savePreference({
        key: item.key,
        value: item.value,
        source_type: item.source_type,
        active: !item.active,
      }),
    onSuccess: () =>
      void client.invalidateQueries({ queryKey: ['preferences'] }),
    onError: (error) => toast.error(error.message),
  })
  const changeKey = (next: string) => {
    setKey(next)
    const suggestion = memorySuggestions.find(([itemKey]) => itemKey === next)
    if (suggestion) setValue(suggestion[1])
  }
  const edit = (item: Preference) => {
    setId(item.id)
    setKey(item.key)
    setValue(
      Array.isArray(item.value) ? item.value.join(', ') : String(item.value)
    )
    setSourceType(item.source_type as (typeof memorySources)[number])
    setActive(item.active)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  return (
    <PageFrame
      title='Memory'
      description='Manage durable preferences explicitly and control how they are used'
    >
      <div className='grid gap-6 xl:grid-cols-[380px_1fr]'>
        <Card className='h-fit'>
          <CardHeader>
            <CardTitle>{id ? 'Edit preference' : 'Add preference'}</CardTitle>
            <CardDescription>
              Only active confirmed long-term values prefill later trip
              requests.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form
              className='space-y-4'
              onSubmit={(event) => {
                event.preventDefault()
                save.mutate()
              }}
            >
              <Field label='Preference key'>
                <select
                  className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                  value={key}
                  onChange={(event) => changeKey(event.target.value)}
                  disabled={Boolean(id)}
                >
                  {memorySuggestions.map(([itemKey]) => (
                    <option value={itemKey} key={itemKey}>
                      {itemKey}
                    </option>
                  ))}
                </select>
                <Input
                  className='mt-2'
                  aria-label='Custom preference key'
                  value={key}
                  onChange={(event) => setKey(event.target.value)}
                  disabled={Boolean(id)}
                />
              </Field>
              <Field label='Value'>
                <Textarea
                  rows={3}
                  value={value}
                  onChange={(event) => setValue(event.target.value)}
                />
              </Field>
              <Field label='Source type'>
                <select
                  className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                  value={sourceType}
                  onChange={(event) =>
                    setSourceType(
                      event.target.value as (typeof memorySources)[number]
                    )
                  }
                >
                  {memorySources.map((source) => (
                    <option key={source} value={source}>
                      {source.replaceAll('_', ' ')}
                    </option>
                  ))}
                </select>
              </Field>
              <label className='flex items-center gap-2 text-sm'>
                <input
                  type='checkbox'
                  checked={active}
                  onChange={(event) => setActive(event.target.checked)}
                />{' '}
                Active
              </label>
              <div className='flex gap-2'>
                <Button type='submit' disabled={save.isPending}>
                  {id ? 'Update preference' : 'Save preference'}
                </Button>
                {id && (
                  <Button
                    type='button'
                    variant='outline'
                    onClick={() => {
                      setId(null)
                      setKey('preferred_currency')
                      setValue('NZD')
                    }}
                  >
                    Cancel
                  </Button>
                )}
              </div>
            </form>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Stored preferences</CardTitle>
            <CardDescription>
              Trip-only constraints and inferred values are visible but do not
              silently become long-term memory.
            </CardDescription>
          </CardHeader>
          <CardContent className='space-y-3'>
            {query.isPending ? (
              <p className={muted}>Loading preferences…</p>
            ) : query.error ? (
              <ErrorNotice
                error={query.error}
                retry={() => void query.refetch()}
              />
            ) : !query.data.length ? (
              <EmptyState
                title='No preferences saved'
                detail='You control what the local workspace remembers. A viewed or saved place alone does not create a preference.'
              />
            ) : (
              query.data.map((item) => (
                <div
                  className='flex flex-col gap-3 rounded-lg border p-4 sm:flex-row sm:items-start sm:justify-between'
                  key={item.id}
                >
                  <div className='min-w-0'>
                    <div className='flex flex-wrap items-center gap-2'>
                      <p className='font-medium'>{item.key}</p>
                      <StatusPill
                        status={item.active ? 'completed' : 'draft'}
                      />
                    </div>
                    <p className='mt-1 text-sm break-words'>
                      {typeof item.value === 'string'
                        ? item.value
                        : JSON.stringify(item.value)}
                    </p>
                    <p className='mt-2 text-xs text-muted-foreground'>
                      {item.source_type.replaceAll('_', ' ')} · updated{' '}
                      {formatDate(item.updated_at)}
                    </p>
                  </div>
                  <div className='flex shrink-0 items-center gap-2'>
                    <Button
                      size='sm'
                      variant='outline'
                      onClick={() => edit(item)}
                    >
                      Edit
                    </Button>
                    <Button
                      size='sm'
                      variant='outline'
                      onClick={() => toggle.mutate(item)}
                    >
                      {item.active ? 'Disable' : 'Enable'}
                    </Button>
                    <Button
                      size='icon'
                      variant='ghost'
                      aria-label={`Delete ${item.key}`}
                      onClick={() => remove.mutate(item.id)}
                    >
                      <Trash2 className='text-destructive' />
                    </Button>
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>How preference memory is applied</CardTitle>
          <CardDescription>
            Preference provenance remains visible to the agent and in the
            request snapshot.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className='grid gap-3 md:grid-cols-2 xl:grid-cols-4'>
            {memorySources.map((source) => (
              <div key={source} className='rounded-lg border p-4'>
                <p className='text-sm font-medium'>
                  {source.replaceAll('_', ' ')}
                </p>
                <p className='mt-2 text-xs leading-5 text-muted-foreground'>
                  {source === 'CONFIRMED_LONG_TERM_MEMORY'
                    ? 'Active values prefill new trip forms. You can override each value before saving.'
                    : source === 'SINGLE_TRIP_CONSTRAINT'
                      ? 'Applies to a single saved trip and is not reused for later trips.'
                      : source === 'INFERRED_PREFERENCE'
                        ? 'Stored as an inference and shown separately; it is not silently promoted.'
                        : 'Explicit values remain visible, but only values you classify as confirmed long-term memory prefill later trips.'}
                </p>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
      <LayeredMemoryPanel />
    </PageFrame>
  )
}

const layeredMemoryTypes = ['EPISODIC', 'SEMANTIC', 'PROCEDURAL'] as const
const layeredMemoryProvenance = [
  'USER_EXPLICIT',
  'USER_CONFIRMED',
  'AGENT_INFERRED',
  'SYSTEM_OBSERVED',
  'USER_FEEDBACK',
  'IMPORT',
] as const
const memoryStrategies = [
  'NO_MEMORY',
  'STRUCTURED_MEMORY',
  'SEMANTIC_MEMORY',
  'HYBRID_MEMORY',
] as const
const contextStrategies = [
  'FULL_HISTORY',
  'SLIDING_WINDOW',
  'RELEVANT_MEMORY_RETRIEVAL',
  'STRUCTURED_COMPRESSION',
] as const

type MemoryDraft = {
  memory_type: LayeredMemory['memory_type']
  key: string
  value: string
  confidence: string
  provenance: LayeredMemory['provenance']
  user_confirmed: boolean
  enabled: boolean
  source_ref: string
  tags: string
  expires_at: string
}

const emptyMemoryDraft: MemoryDraft = {
  memory_type: 'SEMANTIC',
  key: 'preferred_transportation',
  value: 'driving',
  confidence: '1',
  provenance: 'USER_EXPLICIT',
  user_confirmed: true,
  enabled: true,
  source_ref: '',
  tags: '',
  expires_at: '',
}

function LayeredMemoryPanel() {
  const client = useQueryClient()
  const entries = useQuery({
    queryKey: ['memory-entries'],
    queryFn: api.memoryEntries,
  })
  const [editingId, setEditingId] = useState<string | null>(null)
  const [draft, setDraft] = useState<MemoryDraft>(emptyMemoryDraft)
  const [previewGoal, setPreviewGoal] = useState(
    'Plan a relaxed road trip to Rotorua.'
  )
  const [previewRequest, setPreviewRequest] = useState(
    '{"budget_total_minor": 250000, "transportation": null}'
  )
  const [memoryStrategy, setMemoryStrategy] =
    useState<(typeof memoryStrategies)[number]>('HYBRID_MEMORY')
  const [contextStrategy, setContextStrategy] = useState<
    (typeof contextStrategies)[number]
  >('STRUCTURED_COMPRESSION')
  const [evaluation, setEvaluation] = useState<MemoryEvaluation | null>(null)
  const [previewResult, setPreviewResult] = useState<Awaited<
    ReturnType<typeof api.previewMemoryContext>
  > | null>(null)

  const refresh = () =>
    void client.invalidateQueries({ queryKey: ['memory-entries'] })
  const save = useMutation({
    mutationFn: async () => {
      let value: unknown = draft.value
      try {
        value = JSON.parse(draft.value) as unknown
      } catch {
        /* plain text is a valid memory value */
      }
      const body = {
        memory_type: draft.memory_type,
        key: draft.key.trim(),
        value,
        confidence: Number(draft.confidence),
        provenance: draft.provenance,
        user_confirmed: draft.user_confirmed,
        enabled: draft.enabled,
        source_ref: draft.source_ref.trim() || null,
        tags: draft.tags
          .split(',')
          .map((tag) => tag.trim())
          .filter(Boolean),
        expires_at: draft.expires_at
          ? `${draft.expires_at}T23:59:59+00:00`
          : null,
      }
      return editingId
        ? api.updateMemoryEntry(editingId, body)
        : api.createMemoryEntry(body)
    },
    onSuccess: () => {
      toast.success('Memory record saved.')
      setEditingId(null)
      setDraft(emptyMemoryDraft)
      refresh()
    },
    onError: (error) => toast.error(error.message),
  })
  const toggle = useMutation({
    mutationFn: (entry: LayeredMemory) =>
      api.updateMemoryEntry(entry.id, { enabled: !entry.enabled }),
    onSuccess: refresh,
    onError: (error) => toast.error(error.message),
  })
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteMemoryEntry(id),
    onSuccess: () => {
      toast.success('Memory record deleted.')
      refresh()
    },
    onError: (error) => toast.error(error.message),
  })
  const runEvaluation = useMutation({
    mutationFn: api.evaluateMemoryContext,
    onSuccess: (result) => {
      setEvaluation(result)
      toast.success('Offline memory comparison completed.')
    },
    onError: (error) => toast.error(error.message),
  })
  const runPreview = () => {
    let currentRequest: Record<string, unknown>
    try {
      const parsed: unknown = JSON.parse(previewRequest)
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed))
        throw new Error('Current request must be a JSON object.')
      currentRequest = parsed as Record<string, unknown>
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : 'Current request JSON is invalid.'
      )
      return
    }
    api
      .previewMemoryContext({
        goal: previewGoal,
        current_request: currentRequest,
        requested_preference_keys: [
          'preferred_transportation',
          'travel_style',
          'accommodation_preference',
          'max_daily_driving_minutes',
          'max_walking_distance_km',
        ],
        memory_strategy: memoryStrategy,
        context_strategy: contextStrategy,
        permissions: {
          may_book: false,
          may_pay: false,
          may_use_paid_api: false,
        },
        tool_sources: [],
        task_state: { status: 'draft' },
        token_budget: 4000,
      })
      .then(setPreviewResult)
      .catch((error: unknown) =>
        toast.error(
          error instanceof Error ? error.message : 'Context preview failed.'
        )
      )
  }

  const edit = (entry: LayeredMemory) => {
    setEditingId(entry.id)
    setDraft({
      memory_type: entry.memory_type,
      key: entry.key,
      value:
        typeof entry.value === 'string'
          ? entry.value
          : JSON.stringify(entry.value, null, 2),
      confidence: String(entry.confidence),
      provenance: entry.provenance,
      user_confirmed: entry.user_confirmed,
      enabled: entry.enabled,
      source_ref: entry.source_ref ?? '',
      tags: entry.tags.join(', '),
      expires_at: entry.expires_at?.slice(0, 10) ?? '',
    })
  }

  return (
    <section className='space-y-6'>
      <Card>
        <CardHeader>
          <CardTitle>Layered memory records</CardTitle>
          <CardDescription>
            Working memory is assembled per task. Episodic, semantic, and
            procedural records persist with confidence, provenance,
            confirmation, and expiry metadata.
          </CardDescription>
        </CardHeader>
        <CardContent className='grid gap-6 xl:grid-cols-[380px_1fr]'>
          <form
            className='space-y-3'
            onSubmit={(event) => {
              event.preventDefault()
              save.mutate()
            }}
          >
            <h3 className='font-medium'>
              {editingId ? 'Edit record' : 'Add record'}
            </h3>
            <Field label='Memory type'>
              <select
                className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                value={draft.memory_type}
                onChange={(event) =>
                  setDraft({
                    ...draft,
                    memory_type: event.target
                      .value as MemoryDraft['memory_type'],
                  })
                }
              >
                {layeredMemoryTypes.map((type) => (
                  <option key={type}>{type}</option>
                ))}
              </select>
            </Field>
            <Field label='Key'>
              <Input
                value={draft.key}
                onChange={(event) =>
                  setDraft({ ...draft, key: event.target.value })
                }
                required
                maxLength={120}
              />
            </Field>
            <Field label='Value (JSON or plain text)'>
              <Textarea
                rows={4}
                value={draft.value}
                onChange={(event) =>
                  setDraft({ ...draft, value: event.target.value })
                }
                required
              />
            </Field>
            <div className='grid gap-3 sm:grid-cols-2'>
              <Field label='Confidence (0–1)'>
                <Input
                  type='number'
                  min='0'
                  max='1'
                  step='0.01'
                  value={draft.confidence}
                  onChange={(event) =>
                    setDraft({ ...draft, confidence: event.target.value })
                  }
                  required
                />
              </Field>
              <Field label='Provenance'>
                <select
                  className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                  value={draft.provenance}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      provenance: event.target
                        .value as MemoryDraft['provenance'],
                    })
                  }
                >
                  {layeredMemoryProvenance.map((source) => (
                    <option key={source}>{source}</option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label='Tags (comma separated)'>
              <Input
                value={draft.tags}
                onChange={(event) =>
                  setDraft({ ...draft, tags: event.target.value })
                }
              />
            </Field>
            <Field label='Source reference (optional)'>
              <Input
                value={draft.source_ref}
                onChange={(event) =>
                  setDraft({ ...draft, source_ref: event.target.value })
                }
                maxLength={200}
              />
            </Field>
            <Field label='Expires on (optional)'>
              <Input
                type='date'
                value={draft.expires_at}
                onChange={(event) =>
                  setDraft({ ...draft, expires_at: event.target.value })
                }
              />
            </Field>
            <div className='flex flex-wrap gap-4 text-sm'>
              <label className='flex items-center gap-2'>
                <input
                  type='checkbox'
                  checked={draft.user_confirmed}
                  onChange={(event) =>
                    setDraft({ ...draft, user_confirmed: event.target.checked })
                  }
                />{' '}
                User confirmed
              </label>
              <label className='flex items-center gap-2'>
                <input
                  type='checkbox'
                  checked={draft.enabled}
                  onChange={(event) =>
                    setDraft({ ...draft, enabled: event.target.checked })
                  }
                />{' '}
                Enabled
              </label>
            </div>
            <div className='flex gap-2'>
              <Button type='submit' disabled={save.isPending}>
                {editingId ? 'Update memory' : 'Save memory'}
              </Button>
              {editingId && (
                <Button
                  type='button'
                  variant='outline'
                  onClick={() => {
                    setEditingId(null)
                    setDraft(emptyMemoryDraft)
                  }}
                >
                  Cancel
                </Button>
              )}
            </div>
          </form>
          <div className='space-y-3'>
            <h3 className='font-medium'>Stored records</h3>
            {entries.isPending ? (
              <p className={muted}>Loading memory records…</p>
            ) : entries.error ? (
              <ErrorNotice
                error={entries.error}
                retry={() => void entries.refetch()}
              />
            ) : !entries.data.length ? (
              <EmptyState
                title='No layered memory records'
                detail='The existing preference store remains available above. Create a record here to explore episodic, semantic, and procedural memory.'
              />
            ) : (
              entries.data.map((entry) => (
                <article className='rounded-lg border p-4' key={entry.id}>
                  <div className='flex flex-wrap items-start justify-between gap-3'>
                    <div className='min-w-0'>
                      <div className='flex flex-wrap items-center gap-2'>
                        <span className='rounded-full bg-muted px-2 py-0.5 text-xs'>
                          {entry.memory_type}
                        </span>
                        <p className='font-medium'>{entry.key}</p>
                        <span
                          className={`rounded-full px-2 py-0.5 text-xs ${entry.enabled ? 'bg-emerald-500/10 text-emerald-700' : 'bg-muted text-muted-foreground'}`}
                        >
                          {entry.enabled ? 'Enabled' : 'Disabled'}
                        </span>
                      </div>
                      <pre className='mt-2 overflow-x-auto text-sm break-words whitespace-pre-wrap'>
                        {JSON.stringify(entry.value, null, 2)}
                      </pre>
                      <p className='mt-2 text-xs text-muted-foreground'>
                        Confidence {entry.confidence.toFixed(2)} ·{' '}
                        {entry.provenance} ·{' '}
                        {entry.user_confirmed
                          ? 'user confirmed'
                          : 'not confirmed'}
                      </p>
                      <p className='mt-1 text-xs text-muted-foreground'>
                        Tags: {entry.tags.join(', ') || 'none'} · Expires:{' '}
                        {entry.expires_at
                          ? formatDate(entry.expires_at)
                          : 'never'}{' '}
                        · Updated {formatDate(entry.updated_at)}
                      </p>
                      {entry.source_ref && (
                        <p className='mt-1 text-xs break-all text-muted-foreground'>
                          Source: {entry.source_ref}
                        </p>
                      )}
                    </div>
                    <div className='flex shrink-0 gap-2'>
                      <Button
                        size='sm'
                        variant='outline'
                        onClick={() => edit(entry)}
                      >
                        Edit
                      </Button>
                      <Button
                        size='sm'
                        variant='outline'
                        onClick={() => toggle.mutate(entry)}
                      >
                        {entry.enabled ? 'Disable' : 'Enable'}
                      </Button>
                      <Button
                        size='sm'
                        variant='ghost'
                        onClick={() => remove.mutate(entry.id)}
                      >
                        Delete
                      </Button>
                    </div>
                  </div>
                </article>
              ))
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Context preview</CardTitle>
          <CardDescription>
            Compare memory retrieval and context shaping. Core request,
            constraints, permissions, source metadata, plan, and task state
            remain protected. Token count is an approximate character-based
            estimate.
          </CardDescription>
        </CardHeader>
        <CardContent className='grid gap-4 lg:grid-cols-2'>
          <div className='min-w-0 space-y-3'>
            <Field label='Current goal'>
              <Textarea
                className='min-w-0'
                rows={2}
                value={previewGoal}
                onChange={(event) => setPreviewGoal(event.target.value)}
              />
            </Field>
            <Field label='Current request (JSON)'>
              <Textarea
                className='min-w-0'
                rows={4}
                value={previewRequest}
                onChange={(event) => setPreviewRequest(event.target.value)}
              />
            </Field>
            <div className='grid gap-3 sm:grid-cols-2'>
              <Field label='Memory strategy'>
                <select
                  className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                  value={memoryStrategy}
                  onChange={(event) =>
                    setMemoryStrategy(
                      event.target.value as typeof memoryStrategy
                    )
                  }
                >
                  {memoryStrategies.map((strategy) => (
                    <option key={strategy}>{strategy}</option>
                  ))}
                </select>
              </Field>
              <Field label='Context strategy'>
                <select
                  className='h-10 w-full rounded-md border border-input bg-background px-3 text-sm'
                  value={contextStrategy}
                  onChange={(event) =>
                    setContextStrategy(
                      event.target.value as typeof contextStrategy
                    )
                  }
                >
                  {contextStrategies.map((strategy) => (
                    <option key={strategy}>{strategy}</option>
                  ))}
                </select>
              </Field>
            </div>
            <Button onClick={runPreview}>Build context preview</Button>
          </div>
          <div className='min-w-0 rounded-lg border p-4'>
            {previewResult ? (
              <div className='space-y-3'>
                <div>
                  <p className='font-medium'>
                    Estimated {previewResult.estimated_tokens_char_over_4}{' '}
                    tokens (characters ÷ 4)
                  </p>
                  <p className='text-xs text-muted-foreground'>
                    {previewResult.memory_strategy} ·{' '}
                    {previewResult.context_strategy} ·{' '}
                    {previewResult.embedding_method}
                  </p>
                </div>
                <div>
                  <p className='text-sm font-medium'>Effective preferences</p>
                  <pre className='mt-1 overflow-x-auto text-xs break-words whitespace-pre-wrap'>
                    {JSON.stringify(
                      previewResult.effective_preferences,
                      null,
                      2
                    )}
                  </pre>
                </div>
                <p className='text-xs'>
                  Preservation checks:{' '}
                  {Object.values(previewResult.preservation).every(Boolean)
                    ? 'all passed'
                    : 'review required'}
                </p>
                {previewResult.memory_conflicts.length > 0 && (
                  <p className='text-xs text-amber-700'>
                    Conflicting memories require confirmation before use.
                  </p>
                )}
              </div>
            ) : (
              <p className={muted}>
                Preview results will show applied preferences, conflicts, and
                preservation checks.
              </p>
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className='flex flex-wrap items-center justify-between gap-3'>
            <div>
              <CardTitle>Memory and context comparison</CardTitle>
              <CardDescription>
                Frozen synthetic benchmark, 4 memory strategies × 4 context
                strategies, with no model calls.
              </CardDescription>
            </div>
            <Button
              onClick={() => runEvaluation.mutate()}
              disabled={runEvaluation.isPending}
            >
              {runEvaluation.isPending
                ? 'Evaluating…'
                : 'Run offline comparison'}
            </Button>
          </div>
        </CardHeader>
        {evaluation && (
          <CardContent className='space-y-3'>
            <p className='text-xs break-all text-muted-foreground'>
              {evaluation.dataset_version} · {evaluation.dataset_scenario_count}{' '}
              scenarios · SHA-256 {evaluation.dataset_sha256} ·{' '}
              {evaluation.retrieval_method} · live model{' '}
              {evaluation.live_model_validation}
            </p>
            <div className='overflow-x-auto'>
              <table className='w-full min-w-[900px] text-left text-xs'>
                <thead>
                  <tr className='border-b text-muted-foreground'>
                    <th className='p-2'>Memory</th>
                    <th className='p-2'>Context</th>
                    <th className='p-2'>Task success</th>
                    <th className='p-2'>Recall</th>
                    <th className='p-2'>Retrieval accuracy</th>
                    <th className='p-2'>Irrelevant</th>
                    <th className='p-2'>Stale</th>
                    <th className='p-2'>Token reduction</th>
                    <th className='p-2'>Constraint preserved</th>
                  </tr>
                </thead>
                <tbody>
                  {evaluation.summaries.map((row) => (
                    <tr
                      key={`${row.memory_strategy}-${row.context_strategy}`}
                      className='border-b'
                    >
                      <td className='p-2'>{row.memory_strategy}</td>
                      <td className='p-2'>{row.context_strategy}</td>
                      <td className='p-2'>
                        {(row.task_success_rate * 100).toFixed(1)}%
                      </td>
                      <td className='p-2'>
                        {(row.preference_recall * 100).toFixed(1)}%
                      </td>
                      <td className='p-2'>
                        {(row.retrieval_accuracy * 100).toFixed(1)}%
                      </td>
                      <td className='p-2'>
                        {(row.irrelevant_memory_rate * 100).toFixed(1)}%
                      </td>
                      <td className='p-2'>
                        {(row.stale_memory_rate * 100).toFixed(1)}%
                      </td>
                      <td className='p-2'>
                        {(row.mean_context_token_reduction_rate * 100).toFixed(
                          1
                        )}
                        %
                      </td>
                      <td className='p-2'>
                        {(row.constraint_preservation_rate * 100).toFixed(1)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        )}
      </Card>
    </section>
  )
}

function serializePreference(key: string, value: string): unknown {
  if (
    [
      'max_daily_driving_minutes',
      'max_walking_distance_km',
      'accommodation_budget_minor',
    ].includes(key)
  ) {
    const number = Number(value)
    return Number.isFinite(number) ? number : value
  }
  if (['preferred_destinations', 'favourite_activities'].includes(key))
    return value
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean)
  return value.trim()
}

export function SettingsPage() {
  const query = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const client = useQueryClient()
  const { theme, setTheme } = useTheme()
  const [currencyDraft, setCurrencyDraft] = useState<string | null>(null)
  const currency = currencyDraft ?? query.data?.default_currency ?? 'NZD'
  const save = useMutation({
    mutationFn: () => api.updateSettings({ default_currency: currency }),
    onSuccess: () => {
      setCurrencyDraft(null)
      toast.success('Default currency saved.')
      void client.invalidateQueries({ queryKey: ['settings'] })
    },
    onError: (error) => toast.error(error.message),
  })
  return (
    <PageFrame
      title='Settings'
      description='Review the active research configuration and local appearance'
    >
      {query.isPending ? (
        <LoadingCard label='Loading settings…' />
      ) : query.error ? (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      ) : (
        <div className='grid gap-6 xl:grid-cols-2'>
          <Card>
            <CardHeader>
              <CardTitle>Agent runtime</CardTitle>
              <CardDescription>
                Read-only runtime limits are managed through environment
                configuration.
              </CardDescription>
            </CardHeader>
            <CardContent className='space-y-4'>
              <InfoLine label='Model mode' value={query.data.model_mode} />
              <InfoLine
                label='Agent mode (legacy)'
                value={query.data.agent_mode}
              />
              <InfoLine
                label='Model provider'
                value={query.data.model_provider}
              />
              <InfoLine
                label='Live model ready'
                value={query.data.live_model_ready ? 'Yes' : 'No'}
              />
              <InfoLine label='Model name' value={query.data.model_name} />
              <InfoLine label='Travel data mode' value={query.data.data_mode} />
              <InfoLine
                label='Max graph steps'
                value={String(query.data.max_steps)}
              />
              <InfoLine
                label='Max tool calls'
                value={String(query.data.max_tool_calls)}
              />
              <InfoLine
                label='Timeout'
                value={`${query.data.timeout_seconds} seconds`}
              />
              <InfoLine
                label='Max output tokens'
                value={String(query.data.max_output_tokens)}
              />
              <InfoLine
                label='Per-run estimated cost cap'
                value={`USD ${query.data.model_run_cost_cap_usd}`}
              />
              <InfoLine
                label='Batch estimated cost cap'
                value={`USD ${query.data.model_batch_cost_cap_usd}`}
              />
              <InfoLine label='Batch ID' value={query.data.model_batch_id} />
              <InfoLine
                label='Batch estimated usage'
                value={`USD ${query.data.model_batch_estimated_cost_usd}`}
              />
              <InfoLine
                label='Batch reserved'
                value={`USD ${query.data.model_batch_reserved_cost_usd}`}
              />
              <InfoLine
                label='Batch unknown hold'
                value={`USD ${query.data.model_batch_unknown_cost_usd}`}
              />
              <InfoLine
                label='Pricing version'
                value={query.data.model_pricing_version ?? 'Not configured'}
              />
              {query.data.live_model_blockers.length > 0 && (
                <div className='rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-muted-foreground'>
                  <p className='font-medium text-foreground'>
                    Live model is not ready
                  </p>
                  <ul className='mt-2 list-disc space-y-1 pl-4'>
                    {query.data.live_model_blockers.map((blocker) => (
                      <li key={blocker}>{blocker}</li>
                    ))}
                  </ul>
                </div>
              )}
              <div className='rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-muted-foreground'>
                Model caps are enforced with local estimates and do not
                guarantee the provider invoice. Confirmed billing is not
                available in VoyageMind. Calls require both positive caps and a
                versioned input/output price card. API keys stay in the backend
                environment and are never returned to this browser.
              </div>
            </CardContent>
          </Card>
          <div className='space-y-6'>
            <Card>
              <CardHeader>
                <CardTitle>Planning defaults</CardTitle>
                <CardDescription>
                  Default currency is persisted as a user preference.
                </CardDescription>
              </CardHeader>
              <CardContent className='space-y-4'>
                <Field label='Default currency'>
                  <select
                    className='h-10 w-full max-w-sm rounded-md border border-input bg-background px-3 text-sm'
                    value={currency}
                    onChange={(event) => setCurrencyDraft(event.target.value)}
                  >
                    {['NZD', 'AUD', 'USD', 'EUR', 'GBP', 'JPY'].map((item) => (
                      <option key={item}>{item}</option>
                    ))}
                  </select>
                </Field>
                <Button onClick={() => save.mutate()} disabled={save.isPending}>
                  Save default currency
                </Button>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Appearance</CardTitle>
                <CardDescription>
                  Theme is saved locally in the browser.
                </CardDescription>
              </CardHeader>
              <CardContent className='flex flex-wrap gap-2'>
                {(['light', 'dark', 'system'] as const).map((choice) => (
                  <Button
                    key={choice}
                    variant={theme === choice ? 'default' : 'outline'}
                    onClick={() => setTheme(choice)}
                  >
                    {choice === 'light' ? (
                      <Sun />
                    ) : choice === 'dark' ? (
                      <Moon />
                    ) : (
                      <Compass />
                    )}
                    {choice[0].toUpperCase() + choice.slice(1)}
                  </Button>
                ))}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Data and privacy</CardTitle>
                <CardDescription>
                  Local research workspace boundaries
                </CardDescription>
              </CardHeader>
              <CardContent className='space-y-2 text-sm text-muted-foreground'>
                <p>
                  Trips, preferences, tool call summaries, evaluation results
                  and graph checkpoints are stored in PostgreSQL.
                </p>
                <p>
                  Static city coordinates carry Wikidata CC0 provenance. Route
                  durations, accommodation and activities are deterministic
                  simulated estimates. A trip can opt in to separate route and
                  weather observations; only reference-city coordinates are
                  sent, and the solver never treats them as confirmed
                  feasibility.
                </p>
                <p>
                  Fixture runs report no model token usage or cost. No booking
                  or payment action exists in this version.
                </p>
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </PageFrame>
  )
}

function ProviderObservationCard({
  title,
  observation,
}: {
  title: string
  observation?: ProviderObservation
}) {
  if (!observation) return null
  const data =
    observation.data &&
    typeof observation.data === 'object' &&
    !Array.isArray(observation.data)
      ? (observation.data as Record<string, unknown>)
      : null
  const distance = typeof data?.distance_m === 'number' ? data.distance_m : null
  const duration =
    typeof data?.duration_seconds === 'number' ? data.duration_seconds : null
  const daily = Array.isArray(data?.daily)
    ? data.daily
        .filter(
          (row): row is Record<string, unknown> =>
            Boolean(row) && typeof row === 'object'
        )
        .slice(0, 7)
    : []
  const routeCityIds = Array.isArray(data?.city_ids)
    ? data.city_ids.filter((city): city is string => typeof city === 'string')
    : []
  const routeDurations = Array.isArray(data?.durations_seconds)
    ? data.durations_seconds
    : []
  const routedCellCount = routeDurations.reduce(
    (total, row) =>
      total +
      (Array.isArray(row)
        ? row.filter((cell) => typeof cell === 'number').length
        : 0),
    0
  )
  const cityForecasts = Array.isArray(data?.city_forecasts)
    ? data.city_forecasts.filter(
        (row): row is Record<string, unknown> =>
          Boolean(row) && typeof row === 'object'
      )
    : []
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>
          {observation.availability} · {observation.data_mode} ·{' '}
          {observation.freshness}
        </CardDescription>
      </CardHeader>
      <CardContent className='space-y-2 text-sm'>
        {observation.error && (
          <p className='rounded-md border border-amber-500/30 bg-amber-500/5 p-3'>
            {observation.error.message}
          </p>
        )}
        <p className='text-xs text-muted-foreground'>
          {observation.source_title} · {observation.license} · Retrieved{' '}
          {observation.retrieved_at ?? 'not available'}
        </p>
        <p className='text-xs text-muted-foreground'>
          {observation.provider === 'open_meteo' ? (
            <>
              <a
                className='underline'
                href='https://open-meteo.com/'
                target='_blank'
                rel='noreferrer'
              >
                Weather data by Open-Meteo.com
              </a>{' '}
              ·{' '}
              <a
                className='underline'
                href='https://creativecommons.org/licenses/by/4.0/'
                target='_blank'
                rel='noreferrer'
              >
                CC BY 4.0
              </a>
            </>
          ) : observation.provider === 'osrm_demo' ||
            observation.provider === 'nominatim' ? (
            <>
              <a
                className='underline'
                href='https://www.openstreetmap.org/copyright'
                target='_blank'
                rel='noreferrer'
              >
                © OpenStreetMap contributors
              </a>{' '}
              ·{' '}
              {observation.provider === 'osrm_demo'
                ? 'routing by OSRM'
                : 'geocoding by Nominatim'}
            </>
          ) : (
            observation.attribution
          )}
          {' · Cache '}
          {observation.cache_hit
            ? `hit (${observation.cache_age_seconds ?? 0}s)`
            : `${observation.cache_ttl_seconds}s TTL`}
        </p>
        {distance !== null && duration !== null && (
          <div className='grid gap-3 rounded-md bg-muted/50 p-3 sm:grid-cols-3'>
            <InfoLine
              label='Routed distance'
              value={`${(distance / 1000).toFixed(1)} km`}
            />
            <InfoLine
              label='Estimated route time'
              value={`${Math.round(duration / 60)} min`}
            />
            <InfoLine
              label='Route type'
              value={
                typeof data?.route_type === 'string'
                  ? data.route_type.replaceAll('_', ' ').toLowerCase()
                  : 'road route'
              }
            />
          </div>
        )}
        {routeCityIds.length > 0 && (
          <div className='rounded-md bg-muted/50 p-3 text-xs text-muted-foreground'>
            <p className='font-medium text-foreground'>
              Driving matrix · {routeCityIds.length} cities · {routedCellCount}{' '}
              routed directed cells
            </p>
            <p className='mt-1'>
              The table contains road-network distance and duration estimates. A
              separate selected-route request supplies map geometry when every
              planned leg has fresh live evidence.
            </p>
          </div>
        )}
        {cityForecasts.length > 0 && (
          <div className='overflow-x-auto rounded-md border'>
            <table className='w-full min-w-[420px] text-left text-xs'>
              <thead className='bg-muted/50 text-muted-foreground'>
                <tr>
                  <th className='px-3 py-2 font-medium'>City</th>
                  <th className='px-3 py-2 font-medium'>Local timezone</th>
                  <th className='px-3 py-2 font-medium'>Trip dates covered</th>
                  <th className='px-3 py-2 font-medium'>Unknown dates</th>
                </tr>
              </thead>
              <tbody>
                {cityForecasts.map((item, index) => {
                  const forecast =
                    item.forecast && typeof item.forecast === 'object'
                      ? (item.forecast as Record<string, unknown>)
                      : {}
                  const covered = Array.isArray(forecast.trip_dates_covered)
                    ? forecast.trip_dates_covered.join(', ')
                    : 'UNKNOWN'
                  const unknown = Array.isArray(forecast.trip_dates_unknown)
                    ? forecast.trip_dates_unknown.join(', ')
                    : 'UNKNOWN'
                  return (
                    <tr
                      className='border-t'
                      key={`${String(item.city_id)}-${index}`}
                    >
                      <td className='px-3 py-2'>
                        {String(item.city_id ?? '—')}
                      </td>
                      <td className='px-3 py-2'>
                        {String(forecast.timezone ?? 'UNKNOWN')}
                      </td>
                      <td className='px-3 py-2'>{covered}</td>
                      <td className='px-3 py-2'>{unknown}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {daily.length > 0 && (
          <div className='overflow-x-auto rounded-md border'>
            <table className='w-full min-w-[420px] text-left text-xs'>
              <thead className='bg-muted/50 text-muted-foreground'>
                <tr>
                  <th className='px-3 py-2 font-medium'>Local date</th>
                  <th className='px-3 py-2 font-medium'>High / low</th>
                  <th className='px-3 py-2 font-medium'>Rain chance</th>
                  <th className='px-3 py-2 font-medium'>Weather code</th>
                </tr>
              </thead>
              <tbody>
                {daily.map((row, index) => (
                  <tr className='border-t' key={`${String(row.date)}-${index}`}>
                    <td className='px-3 py-2'>{String(row.date ?? '—')}</td>
                    <td className='px-3 py-2'>
                      {typeof row.temperature_2m_max === 'number'
                        ? `${row.temperature_2m_max}° / ${row.temperature_2m_min ?? '—'}°C`
                        : '—'}
                    </td>
                    <td className='px-3 py-2'>
                      {typeof row.precipitation_probability_max === 'number'
                        ? `${row.precipitation_probability_max}%`
                        : '—'}
                    </td>
                    <td className='px-3 py-2'>
                      {String(row.weather_code ?? '—')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className='px-3 py-2 text-[11px] text-muted-foreground'>
              Forecast window {observation.forecast_window?.start ?? 'unknown'}{' '}
              to {observation.forecast_window?.end ?? 'unknown'} · daily values
              shown in provider-local dates.
            </p>
          </div>
        )}
        {data &&
          distance === null &&
          daily.length === 0 &&
          routeCityIds.length === 0 &&
          cityForecasts.length === 0 && (
            <pre className='max-h-80 overflow-auto rounded-md bg-muted p-3 text-xs'>
              {JSON.stringify(data, null, 2)}
            </pre>
          )}
      </CardContent>
    </Card>
  )
}

function NumberField({
  label,
  value,
  onChange,
  min,
  max,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  min?: number
  max?: number
}) {
  return (
    <label className={fieldLabel}>
      {label}
      <Input
        type='number'
        step='any'
        min={min}
        max={max}
        required
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  )
}

export function ReadOnlyToolsPage() {
  const catalog = useQuery({ queryKey: ['providers'], queryFn: api.providers })
  const [placeQuery, setPlaceQuery] = useState('Auckland, New Zealand')
  const [weatherLatitude, setWeatherLatitude] = useState('-36.8509')
  const [weatherLongitude, setWeatherLongitude] = useState('174.7645')
  const [forecastDays, setForecastDays] = useState('3')
  const [originLatitude, setOriginLatitude] = useState('-36.8509')
  const [originLongitude, setOriginLongitude] = useState('174.7645')
  const [destinationLatitude, setDestinationLatitude] = useState('-37.7870')
  const [destinationLongitude, setDestinationLongitude] = useState('175.2793')
  const enabled = catalog.data?.live_provider_calls_enabled === true
  const geocode = useMutation({
    mutationFn: api.geocode,
    onError: (error) => toast.error(error.message),
  })
  const route = useMutation({
    mutationFn: api.routeLookup,
    onError: (error) => toast.error(error.message),
  })
  const weather = useMutation({
    mutationFn: api.weatherLookup,
    onError: (error) => toast.error(error.message),
  })
  const callDisabled = !enabled || catalog.isPending

  return (
    <PageFrame
      title='Read-only travel tools'
      description='Provider policy, explicit live lookups, and traceable data modes'
    >
      {catalog.isPending ? (
        <LoadingCard label='Loading provider catalog…' />
      ) : catalog.error ? (
        <ErrorNotice
          error={catalog.error}
          retry={() => void catalog.refetch()}
        />
      ) : (
        <>
          <div className='rounded-xl border border-amber-500/30 bg-amber-500/5 p-4 text-sm'>
            <p className='font-medium'>
              External requests are{' '}
              {enabled ? 'enabled by server configuration' : 'disabled'}.
            </p>
            <p className='mt-1 text-muted-foreground'>
              {catalog.data.notice} Each live query below runs only after you
              submit it. Do not send a home address, private trip details, or
              other confidential location data. Results remain in the browser
              response and short-lived server memory; they are not saved to trip
              records.
            </p>
            <p className='mt-2 text-xs text-muted-foreground'>
              Model mode: {catalog.data.model_mode} · Travel data mode:{' '}
              {catalog.data.data_mode}. These settings are independent; a
              fixture model can use live read-only data, and a live model can
              use simulated data.
            </p>
          </div>
          <div className='grid gap-4 lg:grid-cols-3'>
            {catalog.data.providers.map((provider) => (
              <Card key={provider.id}>
                <CardHeader>
                  <CardTitle>{provider.id.replaceAll('_', ' ')}</CardTitle>
                  <CardDescription>
                    {provider.capabilities.join(' · ')}
                  </CardDescription>
                </CardHeader>
                <CardContent className='space-y-2 text-sm'>
                  <p>
                    <span className='font-medium'>Status:</span>{' '}
                    {provider.enabled ? 'Enabled' : 'Disabled'} ·{' '}
                    {provider.mode}
                  </p>
                  <p>
                    <span className='font-medium'>License:</span>{' '}
                    {provider.license}
                  </p>
                  <p>
                    <span className='font-medium'>Use:</span>{' '}
                    {provider.commercial_use}
                  </p>
                  <p>
                    <span className='font-medium'>Limits:</span>{' '}
                    {provider.rate_limit}
                  </p>
                  <p>
                    <span className='font-medium'>In-memory cache TTL:</span>{' '}
                    {provider.cache_ttl_seconds}s
                  </p>
                  <a
                    className='inline-flex items-center gap-1 text-primary underline'
                    href={provider.terms_url}
                    target='_blank'
                    rel='noreferrer'
                  >
                    Provider terms and policy{' '}
                    <ExternalLink className='size-3.5' />
                  </a>
                </CardContent>
              </Card>
            ))}
          </div>
          <div className='grid gap-6 xl:grid-cols-2'>
            <Card>
              <CardHeader>
                <CardTitle>Geocode a public place</CardTitle>
                <CardDescription>
                  One explicit Nominatim search; no keystroke autocomplete.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  className='space-y-3'
                  onSubmit={(event) => {
                    event.preventDefault()
                    geocode.mutate(placeQuery)
                  }}
                >
                  <label className={fieldLabel} htmlFor='provider-place-query'>
                    Public city or place name
                  </label>
                  <Input
                    id='provider-place-query'
                    value={placeQuery}
                    maxLength={150}
                    onChange={(event) => setPlaceQuery(event.target.value)}
                  />
                  <p className='text-xs text-muted-foreground'>
                    Nominatim's public service has a strict maximum of 1 request
                    per second for this application, requires attribution and
                    caching, and asks that personal or confidential data not be
                    submitted. See its policy above.
                  </p>
                  <Button
                    type='submit'
                    disabled={
                      callDisabled || geocode.isPending || !placeQuery.trim()
                    }
                  >
                    <Search />
                    {geocode.isPending ? 'Searching…' : 'Search provider'}
                  </Button>
                </form>
              </CardContent>
            </Card>
            <ProviderObservationCard
              title='Geocoding observation'
              observation={geocode.data}
            />
            <Card>
              <CardHeader>
                <CardTitle>Driving route</CardTitle>
                <CardDescription>
                  WGS84 coordinates are sent to the public OSRM demo service.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  className='space-y-3'
                  onSubmit={(event) => {
                    event.preventDefault()
                    route.mutate({
                      origin_latitude: Number(originLatitude),
                      origin_longitude: Number(originLongitude),
                      destination_latitude: Number(destinationLatitude),
                      destination_longitude: Number(destinationLongitude),
                    })
                  }}
                >
                  <div className='grid gap-3 sm:grid-cols-2'>
                    <NumberField
                      label='Route origin latitude'
                      value={originLatitude}
                      onChange={setOriginLatitude}
                      min={-90}
                      max={90}
                    />
                    <NumberField
                      label='Route origin longitude'
                      value={originLongitude}
                      onChange={setOriginLongitude}
                      min={-180}
                      max={180}
                    />
                    <NumberField
                      label='Route destination latitude'
                      value={destinationLatitude}
                      onChange={setDestinationLatitude}
                      min={-90}
                      max={90}
                    />
                    <NumberField
                      label='Route destination longitude'
                      value={destinationLongitude}
                      onChange={setDestinationLongitude}
                      min={-180}
                      max={180}
                    />
                  </div>
                  <p className='text-xs text-muted-foreground'>
                    The demo is for reasonable non-commercial use, at no more
                    than 1 request per second, with no uptime guarantee.
                    Returned road geometry is provider data, not the app's
                    straight-line illustration.
                  </p>
                  <Button
                    type='submit'
                    disabled={callDisabled || route.isPending}
                  >
                    <MapPin />
                    {route.isPending ? 'Routing…' : 'Get route'}
                  </Button>
                </form>
              </CardContent>
            </Card>
            <ProviderObservationCard
              title='Route observation'
              observation={route.data}
            />
            <Card>
              <CardHeader>
                <CardTitle>Weather forecast</CardTitle>
                <CardDescription>
                  Forecast for coordinates and a bounded 1–16 day window.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  className='space-y-3'
                  onSubmit={(event) => {
                    event.preventDefault()
                    weather.mutate({
                      latitude: Number(weatherLatitude),
                      longitude: Number(weatherLongitude),
                      forecast_days: Number(forecastDays),
                    })
                  }}
                >
                  <div className='grid gap-3 sm:grid-cols-3'>
                    <NumberField
                      label='Latitude'
                      value={weatherLatitude}
                      onChange={setWeatherLatitude}
                      min={-90}
                      max={90}
                    />
                    <NumberField
                      label='Longitude'
                      value={weatherLongitude}
                      onChange={setWeatherLongitude}
                      min={-180}
                      max={180}
                    />
                    <NumberField
                      label='Forecast days'
                      value={forecastDays}
                      onChange={setForecastDays}
                      min={1}
                      max={16}
                    />
                  </div>
                  <p className='text-xs text-muted-foreground'>
                    Open-Meteo's free endpoint is limited to non-commercial
                    evaluation and prototyping, supports a forecast horizon of
                    up to 16 days, has no uptime guarantee, and requires CC BY
                    4.0 attribution. Forecasts are model estimates, not
                    guarantees.
                  </p>
                  <Button
                    type='submit'
                    disabled={callDisabled || weather.isPending}
                  >
                    <Compass />
                    {weather.isPending ? 'Loading…' : 'Get forecast'}
                  </Button>
                </form>
              </CardContent>
            </Card>
            <ProviderObservationCard
              title='Forecast observation'
              observation={weather.data}
            />
          </div>
        </>
      )}
    </PageFrame>
  )
}
