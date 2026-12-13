export interface Profile {
  has_code?: boolean
  activity_ids?: number[]
  adult?: boolean
  id: number
  name: string
  daily: number
  lesson_size: number
  reminder: string
}
export type GoalCounts = Record<string, Record<string, number>>
export interface Home extends Profile {
  today_goals?: GoalCounts
  due: number
  due_cards: number
  new: number
  later: number
  total: number
  available: number
  learned: number
  limit: number
  used: number
  checked: number
  correct: number
  attempts: number
  next_due: string | null
  ongoing: boolean
  locked: boolean
  drafts: number
  server_time: string
}
export interface Me {
  role: string
  device_id: number
  timezone: string
  home: Home
  defaults: Omit<Profile, 'id' | 'name'>
}
export type Forms = Record<string, string[]>
export interface Word {
  type: 'word' | 'irregular_verb'
  en: string
  ru: string
  forms?: Forms
  answers?: string[]
  prompts?: Record<string, string>
  example?: string
  explanation?: string
  transcription?: string
  tags?: string[]
  draft_id?: number
  infinitive?: boolean
  conflict?: 'ask' | 'separate' | 'review'
}
export type Direction = 'ru_en' | 'en_ru' | 'written'
export interface Card {
  direction: Direction
  form: string
  score: number
  best: number
  label: string
  last: string | null
  due: string | null
  ready: boolean
  failed: boolean
}
export interface Article extends Word {
  id: number
  forms: Forms
  version: number
  scope: number
}
export interface Assignment extends Article {
  entry_id: number
  cards: Card[]
  sets: string[]
  required: boolean
  source: string
  active: boolean
  introduced: string | null
  learned: string | null
  score: number
  label: string
  due: string | null
  created: string
}
export interface Counts {
  correct: number
  wrong: number
  hint: number
  dont_know: number
}
export interface ReportWord extends Assignment {
  attempts: number
  first: boolean | null
  missed: string[]
  seconds: number
  due_cards: number
  counts: Counts
  first_learned: boolean
}
export interface Report {
  adult?: boolean
  child_id: number
  name: string
  from: string
  to: string
  timezone: string
  dictionary: number
  required: number
  personal: number
  checked: number
  attempts: number
  counts: Counts
  first_correct: number
  first_total: number
  learned: number
  month: number
  first_learned: number
  due: number
  due_cards: number
  seconds: number
  last: string | null
  daily: Record<string, { attempts: number; correct: number; seconds: number }>
  difficult: {
    direction: Direction
    id: number
    en: string
    ru: string
    score: number
    form: string
    failures: number
    attempts: number
    last_miss: string
    answers: string[]
    counts: Counts
  }[]
  words: ReportWord[]
}
export interface Attempt {
  extra?: 'new' | 'review' | 'personal' | 'today'
  direction: Direction
  action: string
  choice: string
  id: number
  at: string
  form: string
  prompt: string
  gap: string
  answer: string
  answers: string[]
  result: string
  before: number
  after: number
  seconds: number
  due: string
  offline: boolean
}
export interface Notice {
  id: number
  child_id: number
  kind: 'added' | 'error' | 'draft' | 'review'
  data: Word & { message?: string }
  assignment_id: number
  entry_id: number
  word?: Word
  created: string
}
export interface ListResult<T> {
  items: T[]
  total: number
  page: number
  limit: number
}
export interface Dictionary extends ListResult<Assignment> {
  locked: boolean
  drafts: { id: number; en: string; kind: string; created: string; data?: Word }[]
}
export interface ImportResult {
  created_entries: number
  children: { child_id: number; assigned: number; already_assigned: number; promoted: number }[]
  rows: { line: number; new: boolean; assigned: number; existing: number; promoted: number }[]
  errors: { line: number; reason: string; conflict?: boolean }[]
  rejected: number
}
export interface Position {
  session_id: number
  target: number
  done: number
  remaining_in_session: number
}
export interface Intro extends Position, Word {
  kind: 'intro'
  intro_id: number
  forms: Forms
}
export interface Prompt extends Position {
  kind: 'question'
  question_id: string
  form: string
  type: string
  gap: string
  prompt: string
  ticket?: string
  opens_at?: string
}
export interface Feedback extends Omit<Prompt, 'kind'> {
  kind: 'feedback'
  result: string
  correct: boolean
  score?: number
  label?: string
  overall?: number
  due?: string
  answer: string
  answers: string[]
  example: string
  explanation: string
  transcription: string
  diff: { op: string; typed: string; target: string }[]
}
export interface Summary extends Position {
  kind: 'summary'
  pending?: boolean
  words: { id: number; ru: string; ok: boolean; due?: string }[]
  recalled: number
  home: Home
}
export interface AdultStep extends Position {
  kind: 'adult'
  question_id: string
  front: string
  back?: string[]
  form: string
  direction: Direction
  choice?: 'know' | 'dont_know'
}
export type Step = Intro | Prompt | Feedback | Summary | AdultStep
export interface Answer {
  question_id: string
  action: 'answer' | 'hint' | 'dont_know'
  answer?: string
  ticket?: string
}
