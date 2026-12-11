import { createContext } from 'react'

export type WorkspaceMode = 'product' | 'research'

type WorkspaceModeState = {
  mode: WorkspaceMode
  setMode: (mode: WorkspaceMode) => void
}

export const WorkspaceModeContext = createContext<WorkspaceModeState | null>(
  null
)
