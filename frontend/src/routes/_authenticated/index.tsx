import { createFileRoute } from '@tanstack/react-router'
import { OverviewPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/')({
  component: OverviewPage,
})
