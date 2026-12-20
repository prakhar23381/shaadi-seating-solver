import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// one variable family for display, UI, condensed map labels and Hindi (weight and width axes)
import '@fontsource-variable/anek-devanagari/standard.css'
import '@fontsource/rozha-one/latin-400.css'
import '@fontsource/rozha-one/devanagari-400.css'
import './index.css'
import App from './App.tsx'
import Crash from './components/Crash.tsx'
import { applyTokens, labConfig } from './lib/lab'

// in development the lab's token overrides apply everywhere, so a tuned palette can be tried on every screen
if (import.meta.env.DEV) applyTokens(labConfig().tokens)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Crash>
      <App />
    </Crash>
  </StrictMode>,
)
