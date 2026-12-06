import { createFileRoute } from '@tanstack/react-router'
import { SettingsPage } from '@/features/voyage/pages'

export const Route = createFileRoute('/_authenticated/settings')({
  component: SettingsPage,
})
