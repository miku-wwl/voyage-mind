import {
  Activity,
  Bookmark,
  BrainCircuit,
  Compass,
  FlaskConical,
  Globe,
  GraduationCap,
  Map,
  Plus,
  Presentation,
  SearchCheck,
  Settings,
} from 'lucide-react'
import { type WorkspaceMode } from '@/context/workspace-mode-context'
import { type NavGroup, type SidebarData } from '../types'

const sidebarData: SidebarData = {
  user: {
    name: 'Local Research Workspace',
    email: 'Local only · no account connected',
    avatar: '/images/voyagemind-mark.svg',
  },
  teams: [
    {
      name: 'VoyageMind',
      logo: Compass,
      plan: 'Autonomous Travel Planning Agent',
    },
  ],
  navGroups: [
    {
      title: 'WORKSPACE',
      items: [
        { title: 'Overview', url: '/', icon: Compass },
        { title: 'New Trip', url: '/new-trip', icon: Plus },
        { title: 'My Trips', url: '/trips', icon: Map },
        { title: 'Saved Places', url: '/places', icon: Bookmark },
        { title: 'Demonstrations', url: '/demos', icon: Presentation },
      ],
    },
    {
      title: 'AGENT',
      items: [
        { title: 'Agent Activity', url: '/agent-activity', icon: Activity },
        { title: 'Memory', url: '/memory', icon: BrainCircuit },
        { title: 'Read-only Tools', url: '/tools', icon: Globe },
      ],
    },
    {
      title: 'RESEARCH',
      items: [
        { title: 'Research Dashboard', url: '/research', icon: SearchCheck },
        { title: 'Evaluation', url: '/evaluation', icon: FlaskConical },
        { title: 'Learning Lab', url: '/learning', icon: GraduationCap },
      ],
    },
    {
      title: 'SYSTEM',
      items: [{ title: 'Settings', url: '/settings', icon: Settings }],
    },
  ],
}

export function navGroupsForMode(mode: WorkspaceMode): NavGroup[] {
  if (mode === 'research') return sidebarData.navGroups

  return sidebarData.navGroups
    .filter((group) => group.title !== 'RESEARCH')
    .map((group) =>
      group.title === 'AGENT'
        ? {
            ...group,
            items: group.items.filter(
              (item) => item.title === 'Agent Activity'
            ),
          }
        : group
    )
}
