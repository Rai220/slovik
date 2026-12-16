import { createRoot } from 'react-dom/client'
import { UpdateNotice } from '../updates'
import { Gate } from '../shared'
import Child from './Child'
createRoot(document.getElementById('root')!).render(
  <>
    <UpdateNotice />
    <Gate>{(session) => <Child session={session} />}</Gate>
  </>,
)
