import { Link, Outlet } from 'react-router-dom'
import { useState } from 'react'
import { Activity, Hotel, Settings, GitCompare, MessageSquare, Search } from 'lucide-react'
import DiagnosticsPanel from './DiagnosticsPanel'

export default function Layout() {
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false)

  return (
    <div className="min-h-screen bg-background">
      {/* Header */}
      <header className="sticky top-0 z-50 w-full border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        <div className="container flex h-14 items-center justify-between px-4 mx-auto max-w-7xl">
          <Link to="/" className="flex items-center gap-2 font-semibold text-lg">
            <Hotel className="h-5 w-5 text-primary" />
            <span>智能酒店甄选</span>
          </Link>

          <nav className="flex items-center gap-4">
            <Link to="/" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground transition-colors">
              <MessageSquare className="h-4 w-4" />
              <span>对话</span>
            </Link>
            <Link to="/search" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground transition-colors">
              <Search className="h-4 w-4" />
              <span>搜索</span>
            </Link>
            <Link to="/compare" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground transition-colors">
              <GitCompare className="h-4 w-4" />
              <span>对比</span>
            </Link>
            <Link to="/preferences" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground transition-colors">
              <Settings className="h-4 w-4" />
              <span>偏好</span>
            </Link>
          </nav>
        </div>
      </header>

      {/* Main */}
      <main className="container mx-auto max-w-7xl px-4 py-4">
        <Outlet />
      </main>
      <button
        type="button"
        onClick={() => setDiagnosticsOpen(true)}
        className="fixed bottom-4 right-4 z-50 rounded-full border border-red-700 bg-red-600 p-3 text-white shadow-lg shadow-red-600/30 backdrop-blur transition hover:bg-red-700 hover:shadow-xl"
        title="诊断"
        aria-label="打开诊断面板"
      >
        <Activity className="h-5 w-5" />
      </button>
      <DiagnosticsPanel open={diagnosticsOpen} onClose={() => setDiagnosticsOpen(false)} />
    </div>
  )
}
