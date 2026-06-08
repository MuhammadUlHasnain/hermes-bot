import React, { useEffect, useState } from 'react'

export default function OpenPositions() {
  const [items, setItems] = useState([])
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    fetch('/api/open-positions')
      .then((r) => r.json())
      .then((json) => {
        if (!cancelled) setItems(Array.isArray(json) ? json : [])
      })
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
          <h1>Open Positions</h1>
          <p className="muted">currently open trades</p>
        </div>
      </div>

      {items.length === 0 ? (
        <p className="muted">No open positions.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Side</th>
                <th>Type</th>
                <th>Size</th>
                <th>Entry Price</th>
                <th>TP</th>
                <th>SL</th>
                <th>Opened At</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row, i) => (
                <tr key={i}>
                  <td>{row.symbol}</td>
                  <td>{row.side}</td>
                  <td><TypeBadge value={row.mode} /></td>
                  <td className="mono">{row.size}</td>
                  <td className="mono">{row.entry_price}</td>
                  <td className="mono">{row.tp}</td>
                  <td className="mono">{row.sl}</td>
                  <td className="mono">{new Date(row.opened_at * 1000).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function TypeBadge({ value }) {
  const v = (value || '').toLowerCase()
  const cls =
    v === 'futures'
      ? 'type-futures'
      : v === 'spot'
        ? 'type-spot'
        : 'badge'
  return <span className={`badge ${cls}`}>{value || '—'}</span>
}
