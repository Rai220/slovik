import { createRoot } from 'react-dom/client'
import { Gate } from '../shared'
import Parent from './Parent'
createRoot(document.getElementById('root')!).render(
  <Gate>{(session) => <Parent session={session} />}</Gate>,
)
