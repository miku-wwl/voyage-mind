import { createFileRoute } from '@tanstack/react-router'
import { MemoryPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/memory')({
  component: MemoryPage,
})
