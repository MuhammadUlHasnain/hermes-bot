import React, { useEffect, useState } from 'react'

export default function Logs() {
  const [log, setLog] = useState('')
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    fetch('/api/log')
      .then((r) => r.text())
      .then((text) => {
        if (!cancelled) setLog(text)
      })
      .catch((e) => {
        if (!cancelled) setError(e.message || String(e))
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error) return <div className="error">Load failed: {error}</div>
  if (!log) return <div className="loading">Loading…</div>

  return (
    <div>
      <div className="topbar">
        <div>
          <h1>Logs</h1>
          <p className="muted">live bot output</p>
        </div>
      </div>
      <div className="logbox">{log}</div>
    </div>
  )
}
