import { createFileRoute } from '@tanstack/react-router'
import { LearningPage } from '@/features/voyage/learning-page'

export const Route = createFileRoute('/_authenticated/learning')({
  component: LearningPage,
})
