import { createFileRoute } from '@tanstack/react-router'
import { TripsPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/trips/')({
  component: TripsPage,
})
