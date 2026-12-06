import { createFileRoute } from '@tanstack/react-router'
import { DemonstrationsPage } from '@/features/voyage/demos-page'

export const Route = createFileRoute('/_authenticated/demos')({
  component: DemonstrationsPage,
})
