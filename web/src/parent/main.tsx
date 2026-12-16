import { createRoot } from 'react-dom/client'
import { UpdateNotice } from '../updates'
import { Gate } from '../shared'
import Parent from './Parent'
createRoot(document.getElementById('root')!).render(
  <>
    <UpdateNotice />
    <Gate>{(session) => <Parent session={session} />}</Gate>
  </>,
)
