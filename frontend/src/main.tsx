import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { Root } from './Root'
// Hardening M2 — the UI font families, served by the application itself
// (`@fontsource/*`, SIL OFL 1.1; notice in `public/licenses/fonts-NOTICE.txt`).
// They were a render-blocking stylesheet on a public font service: with that
// host unreachable the page did not start. The same families and weights as
// before; every file is a same-origin asset of the build, fetched by
// unicode-range only when a character needs it.
import '@fontsource/barlow-condensed/500.css'
import '@fontsource/barlow-condensed/600.css'
import '@fontsource/barlow-condensed/700.css'
import '@fontsource/ibm-plex-mono/400.css'
import '@fontsource/ibm-plex-mono/500.css'
import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'
import '@fontsource/ibm-plex-sans-kr/400.css'
import '@fontsource/ibm-plex-sans-kr/500.css'
import '@fontsource/ibm-plex-sans-kr/600.css'
import './index.css'

const rootEl = document.getElementById('root')
if (!rootEl) throw new Error('#root element missing from index.html')

createRoot(rootEl).render(
  <StrictMode>
    <Root />
  </StrictMode>,
)
