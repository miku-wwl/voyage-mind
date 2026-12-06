import { createFileRoute } from '@tanstack/react-router'
import { EvaluationPage } from '@/features/voyage/evaluation-page'

export const Route = createFileRoute('/_authenticated/evaluation')({
  component: EvaluationPage,
})
