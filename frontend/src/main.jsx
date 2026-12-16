import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// The typeface and the icon font ship with the app (npm packages, SIL OFL 1.1): the page asks no outside server for them.
import '@fontsource/outfit/latin-300.css'
import '@fontsource/outfit/latin-400.css'
import '@fontsource/outfit/latin-500.css'
import '@fontsource/outfit/latin-600.css'
import '@fontsource/outfit/latin-700.css'
import '@fontsource/material-symbols-outlined/latin-400.css'
import './index.scss'
import App from './App.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import { initTheme } from './utils/theme.js'
import { SitesProvider } from './context/SitesContext.jsx'

// Before the first render, so a chosen theme never flashes the other one.
initTheme()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
      <SitesProvider>
        <App />
      </SitesProvider>
    </ErrorBoundary>
  </StrictMode>,
)
