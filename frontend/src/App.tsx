import { useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { NavLink, Route, Routes } from 'react-router-dom'
import { api } from './api'
import { DeletionNotice } from './components/Storage'
import { useLiveUpdates } from './live'
import AgentStudio from './pages/AgentStudio'
import Accounts from './pages/Accounts'
import Analysis from './pages/Analysis'
import ClipEditor, { ClipWorkspace } from './pages/ClipEditor'
import Dashboard from './pages/Dashboard'
import NewProject from './pages/NewProject'
import Performance from './pages/Performance'
import Permissions from './pages/Permissions'
import ProjectDetail from './pages/ProjectDetail'
import Settings from './pages/Settings'
import Shorts from './pages/Shorts'
import Queue from './pages/Queue'
import Moments from './pages/Moments'
import { BrandPage, MusicPage } from './pages/Library'

const icon = (d: string) => (
  <svg viewBox="0 0 20 20" className="size-[18px] shrink-0" fill="none" stroke="currentColor" strokeWidth="1.6">
    <path d={d} strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

type NavItem = { to: string; label: string; icon: ReactNode; end?: boolean }

const NAV: { group: string; items: NavItem[] }[] = [
  { group: 'Create', items: [
    { to: '/', label: 'Overview', end: true, icon: icon('M3.5 10.5l6.5-6 6.5 6M5.5 9v7h9V9') },
    { to: '/new', label: 'New project', icon: icon('M10 4.5v11M4.5 10h11') },
    { to: '/analysis', label: 'Projects', icon: icon('M3.5 15.5l4-5 3 3 6-8M3.5 3.5v13h13') },
    { to: '/moments', label: 'Detected moments', icon: icon('M10 3l2 4.5 5 .5-3.8 3.3 1.1 4.9L10 13.7 5.7 16.2l1.1-4.9L3 8l5-.5z') },
    { to: '/queue', label: 'Processing queue', icon: icon('M4 5h12M4 10h12M4 15h8M15 13.5l2 1.5-2 1.5') },
    { to: '/studio', label: 'Agent Studio', icon: icon('M3.5 5h13M3.5 9h5v6h-5zM10.5 9h6v6h-6zM8.5 3.5v3M13 3.5v3') },
    { to: '/editor', label: 'Clip editor', icon: icon('M4 5.5h12M4 10h12M4 14.5h7M14.5 13v4M12.5 15h4') },
    { to: '/captions', label: 'Captions studio', icon: icon('M3.5 5.5h13v9h-13zM6 9h3M11 9h3M6 11.5h8') },
    { to: '/thumbnails', label: 'Thumbnail studio', icon: icon('M3.5 4.5h13v11h-13zM3.5 13l4-4 3 3 2-2 4 4M13 8a1 1 0 100-2 1 1 0 000 2z') },
  ] },
  { group: 'Library', items: [
    { to: '/music', label: 'Music library', icon: icon('M7.5 14.5V5l8-1.5V13M7.5 14.5a2 2 0 11-4 0 2 2 0 014 0zM15.5 13a2 2 0 11-4 0 2 2 0 014 0z') },
    { to: '/brand', label: 'Brand kit', icon: icon('M4 4.5h7l5 5-6.5 6.5-5.5-5.5zM7.5 8a.5.5 0 100-1 .5.5 0 000 1z') },
  ] },
  { group: 'Publish', items: [
    { to: '/shorts', label: 'YouTube publishing', icon: icon('M6.5 3.5h7a1 1 0 011 1v11a1 1 0 01-1 1h-7a1 1 0 01-1-1v-11a1 1 0 011-1zM8.8 8v4l3.2-2z') },
    { to: '/accounts', label: 'Accounts', icon: icon('M7.5 9a2.5 2.5 0 100-5 2.5 2.5 0 000 5zM3 16c0-2.8 2-4.5 4.5-4.5S12 13.2 12 16M15 7v5M12.5 9.5h5') },
    { to: '/performance', label: 'Performance', icon: icon('M4 16V9M8.5 16V5M13 16v-5M16.5 16V7M3 16.5h14') },
  ] },
  { group: 'Account', items: [
    { to: '/permissions', label: 'Permissions', icon: icon('M3.5 6l6.5 4.5L16.5 6M3.5 5.5h13v9h-13zM12.5 13l1.5 1.5 3-3') },
    { to: '/settings', label: 'Settings', icon: icon('M10 12.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5zM10 3v2M10 15v2M3 10h2M15 10h2M5 5l1.4 1.4M13.6 13.6L15 15M5 15l1.4-1.4M13.6 6.4L15 5') },
  ] },
]

export default function App() {
  const connected = useLiveUpdates()
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, staleTime: 60_000 })
  const [open, setOpen] = useState(false)  // the menu, on a phone

  return (
    <div className="flex h-full">
      {open && <div className="fixed inset-0 z-30 bg-black/50 md:hidden" onClick={() => setOpen(false)} />}
      <aside className={`${open ? 'fixed inset-y-0 left-0 z-40 flex' : 'hidden'} w-60 shrink-0 flex-col border-r border-line bg-panel md:static md:flex`}>
        <div className="flex items-center gap-2.5 px-5 py-5">
          <span className="grid size-8 place-items-center rounded-lg bg-accent text-accent-ink">
            <svg viewBox="0 0 16 16" className="size-4" fill="currentColor">
              <path d="M5 3v10l8-5z" />
            </svg>
          </span>
          <span className="text-[15px] font-semibold tracking-tight">ClipForge AI</span>
        </div>

        <nav className="flex-1 space-y-4 overflow-y-auto px-3" aria-label="Main">
          {NAV.map((g) => (
            <div key={g.group}>
              <div className="px-3 pb-1 text-[11px] font-medium uppercase tracking-wide text-faint">{g.group}</div>
              <div className="space-y-0.5">
                {g.items.map((item) => (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    onClick={() => setOpen(false)}
                    className={({ isActive }) =>
                      `flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${
                        isActive ? 'bg-raised font-medium text-ink' : 'text-soft hover:bg-raised/60 hover:text-ink'
                      }`
                    }
                  >
                    {item.icon}
                    {item.label}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-line px-5 py-4 text-xs text-faint">
          <div className="flex items-center gap-2">
            <span className={`size-2 rounded-full ${connected ? 'bg-good' : 'bg-bad'}`} />
            {connected ? 'Connected' : 'Reconnecting…'}
          </div>
          {system.data && <div className="mt-1.5">Version {system.data.version}</div>}
        </div>
      </aside>

      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="sticky top-0 z-20 flex items-center gap-3 border-b border-line bg-panel px-4 py-3 md:hidden">
          <button type="button" className="btn px-2.5" aria-label="Open the menu" onClick={() => setOpen(true)}>
            <svg viewBox="0 0 20 20" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M3.5 6h13M3.5 10h13M3.5 14h13" strokeLinecap="round" /></svg>
          </button>
          <span className="text-[15px] font-semibold tracking-tight">ClipForge AI</span>
        </div>
        <div className="mx-auto max-w-6xl px-4 py-6 md:px-8 md:py-8">
          <DeletionNotice />
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/new" element={<NewProject />} />
            <Route path="/analysis" element={<Analysis />} />
            <Route path="/analysis/:id" element={<ProjectDetail />} />
            <Route path="/queue" element={<Queue />} />
            <Route path="/moments" element={<Moments />} />
            <Route path="/studio" element={<AgentStudio />} />
            <Route path="/editor" element={<ClipEditor />} />
            <Route path="/captions" element={<ClipWorkspace key="captions" view="captions" />} />
            <Route path="/thumbnails" element={<ClipWorkspace key="thumbnail" view="thumbnail" />} />
            <Route path="/music" element={<MusicPage />} />
            <Route path="/brand" element={<BrandPage />} />
            <Route path="/shorts" element={<Shorts />} />
            <Route path="/accounts" element={<Accounts />} />
            <Route path="/performance" element={<Performance />} />
            <Route path="/permissions" element={<Permissions />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Dashboard />} />
          </Routes>
        </div>
      </main>
    </div>
  )
}
