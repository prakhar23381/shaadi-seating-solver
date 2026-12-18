import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// one variable family for display, UI, condensed map labels and Hindi (weight and width axes)
import '@fontsource-variable/anek-devanagari/standard.css'
import './index.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
