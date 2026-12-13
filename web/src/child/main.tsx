import { createRoot } from 'react-dom/client'
import { Gate } from '../shared'
import Child from './Child'
createRoot(document.getElementById('root')!).render(
  <Gate>{(session) => <Child session={session} />}</Gate>,
)
