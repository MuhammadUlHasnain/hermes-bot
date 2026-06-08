import React, { createContext, useContext, useState, useCallback } from 'react'

const ThemeContext = createContext(null)
export const useTheme = () => useContext(ThemeContext)

export default function ThemeProvider({ children }) {
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const toggleSidebar = useCallback(() => setSidebarOpen((v) => !v), [])
  return (
    <ThemeContext.Provider value={{ sidebarOpen, setSidebarOpen, toggleSidebar }}>
      <div className="dark-app">
        {typeof window !== 'undefined' && <style>{darkCss}</style>}
        {children}
      </div>
    </ThemeContext.Provider>
  )
}

const darkCss = `
:root {
  --bg-0: #080b12;
  --bg-1: #0f1219;
  --bg-2: #151b27;
  --bg-3: #1c2436;
  --text-0: #f4f6fb;
  --text-1: #d5dae5;
  --muted: #8b93a7;
  --accent: #7aa2ff;
  --accent-2: #6ee7b7;
  --border: #232d3f;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: radial-gradient(circle at top left, #111b2e, var(--bg-0));
  color: var(--text-0);
}
`
