import { createFileRoute } from '@tanstack/react-router'
import { NewTripPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/new-trip')({
  component: NewTripPage,
})
