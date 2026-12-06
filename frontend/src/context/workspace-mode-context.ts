import { createContext } from 'react'

export type WorkspaceMode = 'product' | 'research'

export type WorkspaceModeState = {
  mode: WorkspaceMode
  setMode: (mode: WorkspaceMode) => void
}

export const WorkspaceModeContext = createContext<WorkspaceModeState | null>(null)
