import React, { useEffect, useState } from 'react'

export default function Dashboard() {
  const [state, setState] = useState(null)
  const [trades, setTrades] = useState([])
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    Promise.all([
      fetch('/api/state').then((r) => r.json()),
      fetch('/api/trades').then((r) => r.json()),
    ])
      .then(([s, t]) => {
        if (!cancelled) {
          setState(s)
          setTrades(Array.isArray(t) ? t : [])
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e.message || String(e))
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error) return <div className="error">Load failed: {error}</div>
  if (!state) return <div className="loading">Loading…</div>

  const mode = state.mode || 'live'
  const balance = state.balance_usdt ?? '—'
  const pnl = Number(state.daily_pnl ?? 0)
  const open = state.open_positions_count ?? Object.keys(state.open_positions || {}).length

  return (
    <div>
      <div className="topbar">
        <div>
          <h1>Trading Dashboard</h1>
          <p className="muted">{mode}</p>
        </div>
        <div className="pill-row">
          <div className="pill"><span className="muted">Balance</span><span>{balance}</span></div>
          <div className="pill"><span className="muted">PnL</span><span className={pnl >= 0 ? 'up' : 'down'}>{pnl}</span></div>
          <div className="pill"><span className="muted">Positions</span><span>{open}</span></div>
        </div>
      </div>

      <h2>Recent trades</h2>
      {trades.length === 0 ? (
        <p className="muted">No trades yet.</p>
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
              </tr>
            </thead>
            <tbody>
              {trades.map((row, i) => (
                <tr key={i}>
                  <td className="mono">{row.timestamp}</td>
                  <td>{row.symbol}</td>
                  <td>{row.side}</td>
                  <td><TypeBadge value={row.type} /></td>
                  <td className="mono">{row.size}</td>
                  <td className="mono">{row.price}</td>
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
