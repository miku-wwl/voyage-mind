import { useNavigate, useLocation } from '@tanstack/react-router'
import { FlaskConical, PanelsTopLeft } from 'lucide-react'
import { useLayout } from '@/context/layout-provider'
import { useWorkspaceMode } from '@/context/use-workspace-mode'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  useSidebar,
} from '@/components/ui/sidebar'
import { AppTitle } from './app-title'
import { navGroupsForMode } from './data/sidebar-data'
import { NavGroup } from './nav-group'

export function AppSidebar() {
  const { collapsible, variant } = useLayout()
  const { mode, setMode } = useWorkspaceMode()
  const { state, isMobile } = useSidebar()
  const navigate = useNavigate()
  const pathname = useLocation({ select: (location) => location.pathname })
  const navGroups = navGroupsForMode(mode)

  function toggleMode() {
    const nextMode = mode === 'research' ? 'product' : 'research'
    setMode(nextMode)
    const productPaths = [
      '/',
      '/new-trip',
      '/trips',
      '/places',
      '/demos',
      '/agent-activity',
      '/settings',
    ]
    const isProductRoute = productPaths.some((path) =>
      path === '/'
        ? pathname === '/'
        : pathname === path || pathname.startsWith(`${path}/`)
    )
    if (nextMode === 'product' && !isProductRoute) {
      void navigate({ to: '/' })
    }
  }

  return (
    <Sidebar collapsible={collapsible} variant={variant}>
      <SidebarHeader>
        <AppTitle />
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>MODE</SidebarGroupLabel>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                onClick={toggleMode}
                aria-label={`Switch to ${mode === 'research' ? 'product' : 'research'} mode`}
                aria-pressed={mode === 'research'}
                tooltip={`Switch to ${mode === 'research' ? 'product' : 'research'} mode`}
              >
                {mode === 'research' ? <FlaskConical /> : <PanelsTopLeft />}
                <span
                  className={
                    state === 'collapsed' && !isMobile ? 'sr-only' : ''
                  }
                >
                  {mode === 'research' ? 'Research mode' : 'Product mode'}
                </span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarGroup>
        {navGroups.map((props) => (
          <NavGroup key={props.title} {...props} />
        ))}
      </SidebarContent>
      <SidebarFooter>
        <div className='space-y-1 px-3 pb-3'>
          <p className='text-xs font-medium'>Local {mode} workspace</p>
          <p className='text-xs text-muted-foreground'>
            Simulated travel data · no account connected
          </p>
        </div>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
