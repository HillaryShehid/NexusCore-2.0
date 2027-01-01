import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './index.css'
import { isDemoPath } from './lib/api'
import { initLiteMode } from './lib/liteMode'
import { initTheme } from './lib/theme'
import { registerServiceWorker } from './lib/push'
import { BrowserRouter } from 'react-router-dom'

// Detect a slow device before the first render so lite mode applies at once.
initLiteMode()
// Apply the theme the head script already read, so React and the DOM agree.
initTheme()

// On the public demo, start the shell chunk at once instead of waiting for
// React to render the lazy boundary. The real workspace never asks for it.
if (isDemoPath()) {
  void import('./DemoShell')
}

// Push registration is not needed for the first screen. Start it after load.
function scheduleServiceWorker() {
  window.setTimeout(() => {
    void registerServiceWorker()
  }, 900)
}
if (document.readyState === 'complete') {
  scheduleServiceWorker()
} else {
  window.addEventListener('load', scheduleServiceWorker, { once: true })
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
)
