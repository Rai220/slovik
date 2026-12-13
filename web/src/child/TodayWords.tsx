import { useState } from 'react'
import { Check, ChevronRight, Pin, Sparkles, Target } from 'lucide-react'
import type { GoalCounts } from '../types'
import { Spinner, Dialog, Status } from '../shared'
import { wordsText, message } from '../api'
import { complete, goalProgress, wordCount, type Packet } from './pack'

export interface PlanActions {
  plan?: Packet
  start: (plan?: Packet) => void
  busy: boolean
}

export function TodayWords({
  goals,
  plan,
  start,
  busy,
  active = false,
  resume = false,
  open,
  switchToGoals,
}: PlanActions & {
  goals?: GoalCounts
  switchToGoals: () => Promise<void>
  active?: boolean
  resume?: boolean
  open?: () => void
}) {
  const [confirm, ask] = useState(false)
  const [error, warn] = useState('')
  const progress = goalProgress(goals)
  if (!progress.total) return null
  const done = progress.total === progress.learned
  const next = plan?.options?.today
  const title = (
    <>
      <Target />
      <b>Выучить сегодня</b>
      <span>
        {progress.learned} из {progress.total}
      </span>
    </>
  )
  return (
    <section className="panel stack tight today-words">
      {open ? (
        <button className="goal-heading" onClick={open}>
          {title}
          <ChevronRight />
        </button>
      ) : (
        <div className="goal-heading">{title}</div>
      )}
      <progress value={progress.correct} max={progress.target || 1} />
      <p>
        {done
          ? 'Все отмеченные слова закреплены.'
          : active && !resume
            ? 'Можно закончить текущий подход или перейти к отмеченным словам сейчас.'
            : 'Вспомни каждое слово или форму два раза подряд без подсказки.'}
      </p>
      {!done && active && !resume && !next && (
        <button
          className="primary full"
          disabled={busy}
          onClick={() => {
            warn('')
            ask(true)
          }}
        >
          Учить сегодня
        </button>
      )}
      {confirm && (
        <Dialog
          title="Сменить подход?"
          close={() => {
            if (!busy) ask(false)
          }}
        >
          <div className="stack">
            <p>
              Сейчас открыт обычный подход. Сохраним готовые ответы, а незаконченный вопрос закроем без
              оценки. Затем начнём тренировку отмеченных слов.
            </p>
            <Status text={error} />
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                void switchToGoals()
                  .then(() => ask(false))
                  .catch((e) => warn(message(e)))
              }
            >
              {busy ? <Spinner /> : 'Сохранить и перейти'}
            </button>
            <button className="soft" disabled={busy} onClick={() => ask(false)}>
              Остаться в текущем подходе
            </button>
          </div>
        </Dialog>
      )}
      {!done && (next || resume) && (
        <button className="primary full" disabled={busy} onClick={() => start(next)}>
          {resume ? 'Продолжить тренировку' : 'Учить сегодня'}
        </button>
      )}
    </section>
  )
}

export function NewChoices({
  plan,
  start,
  busy,
  personalOnly = false,
}: PlanActions & { personalOnly?: boolean }) {
  const own = plan?.options?.personal
  const fresh = plan?.options?.new
  return (
    <>
      {own && (
        <button
          type="button"
          className="soft full more-choice"
          disabled={busy}
          onClick={() => start(own)}
        >
          <Pin />
          Учить свои слова · {wordCount(own)}
        </button>
      )}
      {!personalOnly && fresh && (
        <button
          type="button"
          className="soft full more-choice"
          disabled={busy}
          onClick={() => start(fresh)}
        >
          <Sparkles />
          Учить новые · {wordsText(wordCount(fresh))}
        </button>
      )}
    </>
  )
}

export function MarkToday({
  streak,
  disabled,
  loading,
  change,
}: {
  streak?: Record<string, number>
  disabled: boolean
  loading: boolean
  change: () => void
}) {
  const done = complete(streak)
  const total = Object.values(streak ?? {}).reduce((sum, n) => sum + n, 0)
  return (
    <button
      className="mark-today"
      type="button"
      aria-pressed={!!streak}
      disabled={disabled || loading}
      onClick={change}
    >
      {loading ? <Spinner /> : done ? <Check /> : <Target />}
      {!streak
        ? 'Мне надо сегодня это выучить'
        : done
          ? 'Закреплено сегодня · убрать'
          : 'На сегодня · ' + total + ' из ' + Object.keys(streak).length * 2 + ' · убрать'}
    </button>
  )
}
