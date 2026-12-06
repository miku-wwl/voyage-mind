import { createFileRoute } from '@tanstack/react-router'
import { ResearchDashboardPage } from '@/features/voyage/research-dashboard'

export const Route = createFileRoute('/_authenticated/research')({
  component: ResearchDashboardPage,
})
