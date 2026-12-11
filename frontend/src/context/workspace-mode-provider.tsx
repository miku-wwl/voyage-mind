import { useState } from 'react'
import { getCookie, setCookie } from '@/lib/cookies'
import {
  WorkspaceModeContext,
  type WorkspaceMode,
} from './workspace-mode-context'

const COOKIE_NAME = 'voyagemind_workspace_mode'
export function WorkspaceModeProvider({
  children,
}: {
  children: React.ReactNode
}) {
  const [mode, updateMode] = useState<WorkspaceMode>(() =>
    getCookie(COOKIE_NAME) === 'research' ? 'research' : 'product'
  )

  const setMode = (next: WorkspaceMode) => {
    setCookie(COOKIE_NAME, next, 60 * 60 * 24 * 365)
    updateMode(next)
  }

  return (
    <WorkspaceModeContext value={{ mode, setMode }}>
      {children}
    </WorkspaceModeContext>
  )
}
