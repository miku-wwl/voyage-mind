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
  Settings,
} from 'lucide-react'
import { type SidebarData } from '../types'

export const sidebarData: SidebarData = {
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
        { title: 'Read-only Tools', url: '/tools', icon: Globe },
      ],
    },
    {
      title: 'AGENT',
      items: [
        { title: 'Agent Activity', url: '/agent-activity', icon: Activity },
        { title: 'Memory', url: '/memory', icon: BrainCircuit },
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
