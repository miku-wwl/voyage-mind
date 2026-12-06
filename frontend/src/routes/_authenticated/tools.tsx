import { createFileRoute } from '@tanstack/react-router'
import { ReadOnlyToolsPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/tools')({
  component: ReadOnlyToolsPage,
})
