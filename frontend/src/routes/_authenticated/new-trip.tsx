import { createFileRoute } from '@tanstack/react-router'
import { NewTripPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/new-trip')({
  validateSearch: (search: Record<string, unknown>) => ({
    demo: typeof search.demo === 'string' ? search.demo : undefined,
  }),
  component: function NewTripRoute() {
    const { demo } = Route.useSearch()
    return <NewTripPage demo={demo} />
  },
})
