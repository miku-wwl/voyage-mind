import { createFileRoute } from '@tanstack/react-router'
import { TripDetailPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/trips/$tripId')({
  component: TripDetailPage,
})
