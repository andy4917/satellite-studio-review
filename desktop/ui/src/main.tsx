import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { Closing } from './screens/Closing'
import { Undrawn } from './screens/Undrawn'
import { Guard } from './ui/Guard'
import './fonts.css'
import './styles.css'

createRoot(document.getElementById('root')!).render(<StrictMode><Guard instead={() => <Undrawn />}><App /></Guard><Closing /></StrictMode>)
