import { describe, expect, it } from 'vitest'
import { navGroupsForMode } from './sidebar-data'

describe('workspace navigation modes', () => {
  it('keeps product navigation focused on trip workflows', () => {
    const groups = navGroupsForMode('product')
    const titles = groups.flatMap((group) =>
      group.items.map((item) => item.title)
    )

    expect(groups.some((group) => group.title === 'RESEARCH')).toBe(false)
    expect(titles).toEqual(
      expect.arrayContaining([
        'Overview',
        'New Trip',
        'My Trips',
        'Saved Places',
        'Demonstrations',
        'Agent Activity',
        'Settings',
      ])
    )
    expect(titles).not.toContain('Memory')
    expect(titles).not.toContain('Read-only Tools')
  })

  it('exposes implemented research tools in research mode', () => {
    const groups = navGroupsForMode('research')
    const titles = groups.flatMap((group) =>
      group.items.map((item) => item.title)
    )

    expect(titles).toEqual(
      expect.arrayContaining([
        'Research Dashboard',
        'Evaluation',
        'Learning Lab',
        'Memory',
        'Read-only Tools',
      ])
    )
  })
})
