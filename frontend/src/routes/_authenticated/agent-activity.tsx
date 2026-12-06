import { createFileRoute } from '@tanstack/react-router'
import { AgentActivityPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/agent-activity')({
  component: AgentActivityPage,
})
