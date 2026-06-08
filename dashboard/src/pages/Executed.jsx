import React, { useEffect, useState } from 'react'

export default function Executed() {
  const [rows, setRows] = useState([])
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    fetch('/api/executed-trades')
      .then((r) => r.json())
      .then((json) => setRows(Array.isArray(json) ? json : []))
      .catch((e) => {
        if (!cancelled) setError(e.message || String(e))
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error) return <div className="error">Load failed: {error}</div>

  return (
    <div>
      <div className="topbar">
        <div>
          <h1>Executed</h1>
          <p className="muted">filled order history</p>
        </div>
      </div>

      {rows.length === 0 ? (
        <p className="muted">No executed trades.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Symbol</th>
                <th>Side</th>
                <th>Type</th>
                <th>Size</th>
                <th>Avg</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i}>
                  <td className="mono">{row.timestamp}</td>
                  <td>{row.symbol}</td>
                  <td>{row.side}</td>
                  <td><TypeBadge value={row.type || row.order_type} /></td>
                  <td className="mono">{row.amount || row.size || '—'}</td>
                  <td className="mono">{row.avg || '—'}</td>
                  <td><StatusBadge status={row.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function StatusBadge({ status }) {
  const v = (status || '').toLowerCase()
  const cls = v === 'filled' ? 'ok' : v === 'rejected' ? 'bad' : 'warn'
  return <span className={`badge ${cls}`}>{status || '—'}</span>
}

function TypeBadge({ value }) {
  const v = (value || '').toLowerCase()
  const cls = v === 'futures' ? 'type-futures' : 'type-spot'
  return <span className={`badge ${cls}`}>{value || '—'}</span>
}
