import React, { useEffect, useState } from 'react'
import { Routes, Route, Link, Navigate } from 'react-router-dom'
import Dashboard from './pages/Dashboard.jsx'
import Decisions from './pages/Decisions.jsx'
import Executed from './pages/Executed.jsx'
import Logs from './pages/Logs.jsx'
import OpenPositions from './pages/OpenPositions.jsx'

export default function App() {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState(null)
  const [collapsed, setCollapsed] = useState(false)

  useEffect(() => {
    let cancelled = false
    fetch('/api/state')
      .then((r) => {
        if (!r.ok) throw new Error(`/api/state ${r.status}`)
        return r.json()
      })
      .then(() => {
        if (!cancelled) setReady(true)
      })
      .catch((e) => {
        if (!cancelled) setError(e.message || String(e))
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error) {
    return (
      <div className="page">
        <h1>Trading Bot Dashboard</h1>
        <p className="error">Backend not reachable: {error}</p>
      </div>
    )
  }

  if (!ready) {
    return (
      <div className="page">
        <h1>Trading Bot Dashboard</h1>
        <p className="loading">Loading…</p>
      </div>
    )
  }

  return (
    <div className={`app-root${collapsed ? ' sidebar-collapsed' : ''}`}>
      <nav className="sidebar">
        <div className="sidebar-header">
          <div className="brand">TRADING BOT</div>
          <button
            className="collapse-btn"
            onClick={() => setCollapsed((v) => !v)}
            aria-label={collapsed ? 'Expand menu' : 'Collapse menu'}
            title={collapsed ? 'Expand' : 'Collapse'}
          >
            {collapsed ? '▸' : '◂'}
          </button>
        </div>
        <ul className="nav-list">
          <li><NavLink to="/" collapsed={collapsed}>Dashboard</NavLink></li>
          <li><NavLink to="/decisions" collapsed={collapsed}>Decisions</NavLink></li>
          <li><NavLink to="/open-positions" collapsed={collapsed}>Open Positions</NavLink></li>
          <li><NavLink to="/executed" collapsed={collapsed}>Executed</NavLink></li>
          <li><NavLink to="/logs" collapsed={collapsed}>Logs</NavLink></li>
        </ul>
      </nav>
      <main className="main">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/decisions" element={<Decisions />} />
          <Route path="/open-positions" element={<OpenPositions />} />
          <Route path="/executed" element={<Executed />} />
          <Route path="/logs" element={<Logs />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  )
}

function NavLink({ to, children, collapsed }) {
  return (
    <Link to={to} className="nav-link">
      {!collapsed && <span className="nav-label">{children}</span>}
    </Link>
  )
}
