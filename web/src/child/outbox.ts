import { database, Failure, get, offline, post, uid } from '../api'
import type { Answer, Assignment, Feedback, Home, ImportResult, Prompt, Word } from '../types'

export interface OfflineState {
  home: Home
  timezone: string
  question: Prompt | null
  reserve: Prompt[]
  words: Assignment[]
}
type Operation =
  | { key: string; path: 'practice/answer'; body: Answer; label: string }
  | { key: string; path: 'personal'; body: { items: Word[]; today?: string }; label: string }
export type Result = {
  op: Operation
  feedback?: Feedback
  personal?: ImportResult & {
    added: number
    drafts: number
    existing: number
    review: number
    accepted?: number
    marked?: number
  }
  error?: string
}
export async function pending() {
  return (await get<Operation[]>('queue')) ?? []
}
export async function enqueue(
  item:
    | Omit<Extract<Operation, { path: 'personal' }>, 'key'>
    | Omit<Extract<Operation, { path: 'practice/answer' }>, 'key'>,
) {
  const db = await database
  const tx = db.transaction('state', 'readwrite')
  const items: Operation[] = (await tx.store.get('queue')) || []
  const old = items.find(
    (o) =>
      o.path === 'practice/answer' &&
      item.path === 'practice/answer' &&
      o.body.question_id === item.body.question_id,
  )
  if (old) {
    await tx.done
    return old.key
  }
  const op = { ...item, key: uid() }
  await tx.store.put([...items, op], 'queue')
  if (item.path === 'practice/answer') {
    const saved: OfflineState | undefined = await tx.store.get('safe')
    if (saved) {
      if (saved.question?.question_id === item.body.question_id) saved.question = null
      saved.reserve = saved.reserve.filter((q) => q.question_id !== item.body.question_id)
      await tx.store.put(saved, 'safe')
    }
    await tx.store.delete('typing')
  }
  await tx.done
  return op.key
}
let draining: Promise<Result[]> | null = null
export function sync() {
  if (!draining)
    draining = drain().finally(() => {
      draining = null
    })
  return draining
}
async function drain() {
  const out: Result[] = []
  if (!navigator.onLine) return out
  const db = await database
  for (const op of await pending()) {
    const result: Result = { op }
    try {
      if (op.path === 'practice/answer') result.feedback = await post<Feedback>(op.path, op.body, op.key)
      else result.personal = await post<NonNullable<Result['personal']>>(op.path, op.body, op.key)
    } catch (e) {
      if (offline(e) || !(e instanceof Failure) || ![400, 404, 409, 422].includes(e.status)) break
      result.error = e.message
    }
    const tx = db.transaction('state', 'readwrite')
    const items: Operation[] = (await tx.store.get('queue')) || []
    await tx.store.put(
      items.filter((d) => d.key !== op.key),
      'queue',
    )
    await tx.done
    out.push(result)
  }
  return out
}
