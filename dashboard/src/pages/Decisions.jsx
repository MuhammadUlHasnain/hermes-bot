import React, { useEffect, useState } from 'react'

export default function Decisions() {
  const [items, setItems] = useState([])
  const [openSymbols, setOpenSymbols] = useState(new Set())
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    Promise.all([
      fetch('/api/decisions').then((r) => r.json()),
      fetch('/api/open-positions').then((r) => r.json()),
    ])
      .then(([decisions, positions]) => {
        if (cancelled) return
        setItems(Array.isArray(decisions) ? decisions : [])
        setOpenSymbols(new Set((Array.isArray(positions) ? positions : []).map((p) => p.symbol)))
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
          <h1>Decisions</h1>
          <p className="muted">trade decision log</p>
        </div>
      </div>

      {items.length === 0 ? (
        <p className="muted">No decisions yet.</p>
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
                <th>Price</th>
                <th>Status</th>
                <th>Position</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row, i) => (
                <tr key={i}>
                  <td className="mono">{row.timestamp}</td>
                  <td>{row.symbol}</td>
                  <td>{row.side}</td>
                  <td><TypeBadge value={row.type} /></td>
                  <td className="mono">{row.size}</td>
                  <td className="mono">{row.price}</td>
                  <td><StatusBadge status={row.status} /></td>
                  <td>
                    <PositionBadge
                      symbol={row.symbol}
                      status={row.status}
                      openSymbols={openSymbols}
                    />
                  </td>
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
  const cls =
    v === 'futures'
      ? 'type-futures'
      : v === 'spot'
        ? 'type-spot'
        : 'badge'
  return <span className={`badge ${cls}`}>{value || '—'}</span>
}

function PositionBadge({ symbol, status, openSymbols }) {
  const isOpen = openSymbols.has(symbol)
  if (!isOpen) {
    return <span className="badge">Closed</span>
  }
  const cls = status === 'filled' ? 'type-futures' : 'warn'
  return <span className={`badge ${cls}`}>Open</span>
}
