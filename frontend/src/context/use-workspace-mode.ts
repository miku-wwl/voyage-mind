import { useContext } from 'react'
import { WorkspaceModeContext } from './workspace-mode-context'

export function useWorkspaceMode() {
  const context = useContext(WorkspaceModeContext)
  if (!context) {
    throw new Error(
      'useWorkspaceMode must be used within WorkspaceModeProvider'
    )
  }
  return context
}
