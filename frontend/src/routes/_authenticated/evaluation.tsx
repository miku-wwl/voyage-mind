import { createFileRoute } from '@tanstack/react-router'
import { EvaluationPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/evaluation')({
  component: EvaluationPage,
})
