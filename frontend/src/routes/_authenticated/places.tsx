import { createFileRoute } from '@tanstack/react-router'
import { PlacesPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/places')({
  component: PlacesPage,
})
