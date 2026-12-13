import { database, type Login } from '../api'
import type { OfflineState } from './outbox'
import type { Lesson } from './pack'

export type Snapshot = { state: OfflineState; lesson?: Lesson }

export async function load(session: Login): Promise<Snapshot | undefined> {
  const tx = (await database).transaction('state')
  const [state, lesson] = await Promise.all([
    tx.store.get('safe') as Promise<OfflineState | undefined>,
    tx.store.get('lesson') as Promise<Lesson | undefined>,
  ])
  if (state?.home.id !== session.child_id) return
  return { state, lesson: lesson?.device === session.device_id ? lesson : undefined }
}

function same(a?: Lesson, b?: Lesson) {
  return (
    a?.packet === b?.packet &&
    a?.phase === b?.phase &&
    a?.events.length === b?.events.length &&
    a?.dirty === b?.dirty
  )
}

// Never put results back after sign-out, or overwrite a newer answer in another tab.
// Commit the new screen before unmounting the old one (including its typing draft).
export async function store(session: Login, old: Snapshot | undefined, value: Snapshot) {
  const tx = (await database).transaction('state', 'readwrite')
  const [login, saved] = await Promise.all([tx.store.get('login'), tx.store.get('lesson')])
  if (login?.token !== session.token || !same(saved, old?.lesson)) {
    await tx.done
    throw Error('В другой вкладке изменилось занятие. Открой приложение заново.')
  }
  if (value.state !== old?.state) await tx.store.put(value.state, 'safe')
  if (value.lesson) await tx.store.put(value.lesson, 'lesson')
  else await tx.store.delete('lesson')
  if (value.lesson?.phase === 'feedback' || value.lesson?.phase === 'done')
    await tx.store.delete('typing')
  await tx.done
}
