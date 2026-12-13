import type { AdultStep, Answer, Feedback, Home, Intro, Position, Prompt, Step, Summary } from '../types'
import type { Choice } from './Study'

type Written = Omit<Prompt, keyof Position> & {
  word: number
  meaning: string
  answers: string[]
  infinitive: boolean
  example: string
  explanation: string
  transcription: string
}
type Flash = Omit<AdultStep, keyof Position> & {
  word: number
  meaning: string
  solution: string[]
}
type Item = Written | Flash | Omit<Intro, keyof Position>
type Decision = {
  action: Answer['action'] | 'know' | 'mistake' | 'intro'
  answer?: string | null
  seconds: number
}

export interface Packet {
  extra?: 'new' | 'review'
  alternative?: Packet
  lesson_id: number
  packet: string
  date: string
  base: number
  target: number
  steps: Item[]
  events: Decision[]
  phase: 'ready' | 'front' | 'feedback' | 'unknown' | 'know' | 'done'
}
export type Receipt = Pick<Packet, 'packet' | 'phase'> & {
  accepted: number
  feedback: Record<string, Feedback | { due: string }>
  summary?: Summary
  next?: Packet | null
}
export interface Lesson extends Packet {
  device: number
  dirty: boolean
  since?: number
  receipt?: Receipt
}

// The server prepares the next approach with the previous receipt. Only one
// of the two optional packets may be started, even without a connection.
export function offered(lesson?: Lesson): Packet | undefined {
  if (lesson?.phase === 'ready') return lesson
  if (lesson?.phase === 'done' && !lesson.dirty) return lesson.receipt?.next ?? undefined
}

export function wordCount(plan: Packet) {
  return new Set(plan.steps.flatMap((step) => (step.kind === 'intro' ? [] : [step.word]))).size
}

function normal(s: string) {
  return s
    .normalize('NFC')
    .replace(/[‘’ʼ‛\x60]/g, "'")
    .trim()
    .replace(/\s+/gu, ' ')
    .toLowerCase()
}
function correct(item: Written, event: Decision) {
  if (event.action !== 'answer') return false
  const value = normal(event.answer || '')
  const typed = item.infinitive && !item.gap ? value.replace(/^to /, '') : value
  return item.answers.some((v) => normal(v) === typed)
}

// Highlight insertions and omissions without accepting a near match as correct.
function difference(answer: string, reference: string): Feedback['diff'] {
  const a = Array.from(normal(answer))
  const b = Array.from(normal(reference))
  const lengths = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1))
  for (let i = a.length - 1; i >= 0; --i) {
    for (let j = b.length - 1; j >= 0; --j) {
      lengths[i][j] =
        a[i] === b[j] ? 1 + lengths[i + 1][j + 1] : Math.max(lengths[i + 1][j], lengths[i][j + 1])
    }
  }
  const parts: Feedback['diff'] = []
  let i = 0,
    j = 0
  while (i < a.length || j < b.length) {
    const op =
      a[i] === b[j]
        ? 'equal'
        : j === b.length || (i < a.length && lengths[i + 1][j] >= lengths[i][j + 1])
          ? 'delete'
          : 'insert'
    if (parts.at(-1)?.op !== op) parts.push({ op, typed: '', target: '' })
    if (op !== 'insert') parts.at(-1)!.typed += a[i++]
    if (op !== 'delete') parts.at(-1)!.target += b[j++]
  }
  return parts
}

function feedback(p: Lesson, q: Written, e: Decision, pos: Position): Feedback {
  const graded = p.receipt?.feedback[q.question_id]
  if (graded && 'kind' in graded) return { ...graded, ...pos }
  const ok = correct(q, e)
  const answer = e.answer || ''
  return {
    ...q,
    ...pos,
    kind: 'feedback',
    answer,
    correct: ok,
    result: e.action !== 'answer' ? e.action : ok ? 'correct' : 'wrong',
    diff: !ok && e.action === 'answer' ? difference(answer, q.answers[0]) : [],
  }
}

function summary(p: Lesson, home: Home, pos: Position): Summary {
  if (p.receipt?.summary) return p.receipt.summary
  const words = new Map<number, Summary['words'][number]>()
  p.events.forEach((e, i) => {
    const q = p.steps[i]
    if (q.kind === 'intro') return
    const entry = words.get(q.word) ?? { id: q.word, ru: q.meaning, ok: true }
    entry.ok &&= q.kind === 'adult' ? e.action === 'know' : correct(q, e)
    words.set(q.word, entry)
  })
  const list = Array.from(words.values())
  return {
    ...pos,
    kind: 'summary',
    pending: true,
    words: list,
    recalled: list.filter((w) => w.ok).length,
    home,
  }
}

export function display(p: Lesson, home: Home): Step | null {
  if (p.phase === 'ready') return null
  const n = p.events.length
  const done = p.base + p.events.filter((e) => e.action !== 'intro').length
  const pos = { session_id: p.lesson_id, done, target: p.target, remaining_in_session: p.target - done }
  if (p.phase === 'done') return summary(p, home, pos)
  const index = p.phase === 'feedback' || p.phase === 'unknown' ? n - 1 : n
  const step = p.steps[index]
  if (step.kind === 'question' && p.phase === 'feedback') return feedback(p, step, p.events[index], pos)
  if (step.kind === 'adult' && (p.phase === 'know' || p.phase === 'unknown')) {
    return { ...step, ...pos, back: step.solution, choice: p.phase === 'know' ? 'know' : 'dont_know' }
  }
  return { ...step, ...pos }
}

// Only confirmed choices enter the log. A revealed "know" stays reversible
// across reloads, even if the server has already acknowledged that screen.
export function move(p: Lesson, action: Answer | Choice | 'start' | 'intro'): Lesson {
  const now = Date.now()
  const seconds = Math.max(0, Math.min(60, Math.round((now - (p.since ?? now)) / 1000)))
  const next = { ...p, dirty: true }
  const step = p.steps[p.events.length]
  function append(decision: Omit<Decision, 'seconds'>) {
    next.events = [...p.events, { ...decision, seconds }]
  }
  if (action === 'start' && p.phase === 'ready') {
    next.phase = 'front'
  } else if (p.phase === 'front' && step.kind === 'intro' && action === 'intro') {
    append({ action })
  } else if (
    p.phase === 'front' &&
    step.kind === 'question' &&
    typeof action === 'object' &&
    action.question_id === step.question_id
  ) {
    append({ action: action.action, answer: action.answer })
    next.phase = 'feedback'
  } else if (p.phase === 'front' && step.kind === 'adult' && action === 'know') {
    next.phase = 'know'
  } else if (p.phase === 'front' && step.kind === 'adult' && action === 'dont_know') {
    append({ action })
    next.phase = 'unknown'
  } else if (
    (p.phase === 'know' && (action === 'mistake' || action === 'next')) ||
    ((p.phase === 'unknown' || p.phase === 'feedback') && action === 'next')
  ) {
    if (p.phase === 'know') append({ action: action === 'mistake' ? 'mistake' : 'know' })
    next.phase = next.events.length === p.steps.length ? 'done' : 'front'
  } else return p
  if (next.phase === 'front') next.since = now
  return next
}
