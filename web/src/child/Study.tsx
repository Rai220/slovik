import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronLeft,
  Eye,
  Heart,
  Lightbulb,
  RotateCw,
  SkipForward,
  Star,
  Timer,
} from 'lucide-react'
import { dateTime, formNames, get, put, wordsText } from '../api'
import { AudioButton, Bird, Dialog, Score, Spinner, Status } from '../shared'
import type { AdultStep, Answer, Feedback, GoalCounts, Prompt, Step, Word } from '../types'
import { wordCount, goalProgress, type Packet } from './pack'
import { NewChoices } from './TodayWords'

export function WordView({ word }: { word: Word }) {
  const verb = word.type === 'irregular_verb'
  return (
    <div className="word-view stack">
      <div>
        <div className="row center-en">
          <h2 lang="en">{word.en}</h2>
          {!verb && <AudioButton text={word.en} />}
        </div>
        {word.transcription && <small>{word.transcription}</small>}
        <p className="meaning">{word.ru}</p>
      </div>
      {verb && (
        <div className="verb-table">
          {['v1', 'v2', 'v3'].map((f) => (
            <div key={f} className="spread">
              <div>
                <small>{formNames[f]}</small>
                <b lang="en">{word.forms?.[f].join(' / ')}</b>
              </div>
              <AudioButton text={word.forms?.[f][0] || ''} />
            </div>
          ))}
        </div>
      )}
      {word.example && (
        <p lang="en" className="example">
          {word.example}
        </p>
      )}
      {word.explanation && <p>{word.explanation}</p>}
    </div>
  )
}
export function Recall({
  question: q,
  submit,
  busy,
}: {
  question: Prompt
  submit: (answer: Answer) => void
  busy: boolean
}) {
  const [text, setText] = useState('')
  const [hint, ask] = useState(false)
  const [error, warn] = useState('')
  const field = useRef<HTMLInputElement>(null)
  useEffect(() => {
    let mounted = true
    get<{ id: string; answer: string }>('typing').then((existing) => {
      if (mounted && existing?.id === q.question_id) setText((t) => t || existing.answer)
    })
    return () => {
      mounted = false
    }
  }, [q.question_id])
  function send(action: Answer['action']) {
    if (busy) return
    if (action === 'answer' && !text.trim()) {
      warn('Сначала напиши свой ответ')
      field.current?.focus()
      return
    }
    submit({
      question_id: q.question_id,
      action,
      ...(action === 'answer' ? { answer: text } : {}),
      ...(q.ticket ? { ticket: q.ticket } : {}),
    })
  }
  return (
    <form
      className="recall"
      onSubmit={(e) => {
        e.preventDefault()
        send('answer')
      }}
    >
      <div className="ask-head">
        <span className="pill blue">
          {q.form === 'word' ? 'Переведи на английский' : formNames[q.form]}
        </span>
        <h1>{q.prompt}</h1>
        {q.gap ? (
          <p className="example" lang="en">
            {q.gap}
          </p>
        ) : (
          q.form !== 'word' && (
            <p>
              {q.form === 'v1'
                ? 'Напиши начальную форму'
                : q.form === 'v2'
                  ? 'Напиши вторую форму для прошедшего времени'
                  : 'Напиши третью форму, как после have или has'}
            </p>
          )
        )}
      </div>
      <label className="answer-box">
        {q.gap ? 'Что стоит на месте пропуска?' : 'Твой ответ'}
        <input
          ref={field}
          value={text}
          disabled={busy}
          lang="en"
          placeholder="Напиши по-английски"
          autoCorrect="off"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          enterKeyHint="done"
          maxLength={300}
          onFocus={() => {
            setTimeout(() => field.current?.scrollIntoView({ block: 'center', behavior: 'smooth' }), 350)
          }}
          onChange={(e) => {
            const answer = e.target.value
            setText(answer)
            warn('')
            void put('typing', { id: q.question_id, answer })
          }}
        />
      </label>
      <Status text={error} />
      <button className="primary large full" disabled={busy}>
        {busy ? (
          <>
            <Spinner />
            Проверяем…
          </>
        ) : (
          <>
            Проверить <ArrowRight />
          </>
        )}
      </button>
      <div className="spread assists">
        <button type="button" onClick={() => send('dont_know')} disabled={busy}>
          <SkipForward />
          Не знаю
        </button>
        <button type="button" onClick={() => ask(true)} disabled={busy || !!q.ticket}>
          <Lightbulb />
          Подсказка
        </button>
      </div>
      {hint && (
        <Dialog title="Показать ответ?" close={() => ask(false)}>
          <div className="stack">
            <p>Подсказка завершит вопрос. Балл этой формы станет 0, и мы повторим её снова.</p>
            <button
              type="button"
              className="primary"
              onClick={() => {
                ask(false)
                send('hint')
              }}
            >
              <Eye />
              Показать ответ
            </button>
            <button type="button" className="soft" onClick={() => ask(false)}>
              Попробую сам
            </button>
          </div>
        </Dialog>
      )}
    </form>
  )
}
export function FeedbackView({ step: s }: { step: Feedback }) {
  return (
    <div className="feedback stack">
      <div className={'verdict ' + (s.correct ? 'good' : 'try')}>
        {s.correct ? <Check /> : <Heart />}
        {s.correct ? 'Правильно!' : s.result === 'wrong' ? 'Разберём ответ' : 'Давай запомним'}
      </div>
      <small>
        {s.prompt} {s.form !== 'word' && ' · ' + s.form.toUpperCase()}
      </small>
      {s.result === 'wrong' && (
        <div className="diff">
          <small>Твой ответ</small>
          <div className="spell-diff" lang="en">
            {s.diff.map((d, i) => (
              <span key={i}>{d.op === 'equal' ? d.typed : d.typed && <del>{d.typed}</del>}</span>
            ))}
          </div>
        </div>
      )}
      <div>
        {s.result === 'wrong' && <small>Верный ответ</small>}
        <div className="row center-en">
          <h2 lang="en">
            {s.result === 'wrong'
              ? s.diff.map((d, i) => (
                  <span key={i}>
                    {d.op === 'equal' ? d.target : d.target && <ins className="letter">{d.target}</ins>}
                  </span>
                ))
              : s.answers.join(' / ')}
          </h2>
          <AudioButton text={s.answers[0]} />
        </div>
        {s.result === 'wrong' && s.answers.length > 1 && (
          <p>Также подходит {s.answers.slice(1).join(' / ')}</p>
        )}
        {s.transcription && <p>{s.transcription}</p>}
      </div>
      {s.example && <p className="example">{s.example}</p>}
      {s.explanation && <p>{s.explanation}</p>}
      {s.score !== undefined && s.label && s.due && (
        <div className="center-en wrap row">
          <Score value={s.score} label={s.label} />
          <small className="row">
            <Timer size={16} />
            Повтор {dateTime(s.due)}
          </small>
        </div>
      )}
    </div>
  )
}
export type Choice = 'know' | 'dont_know' | 'next' | 'mistake'
function Adult({ step, busy, choose }: { step: AdultStep; busy: boolean; choose: (c: Choice) => void }) {
  const shown = !!step.back
  return (
    <div className="flash">
      <div className="flash-face" aria-live="polite">
        {step.form !== 'word' && <small className="pill blue">{formNames[step.form]}</small>}
        <h1 lang={step.direction === 'ru_en' ? 'ru' : 'en'}>{step.front}</h1>
        {shown && (
          <div className="flash-back" lang={step.direction === 'ru_en' ? 'en' : 'ru'}>
            {step.back!.join(' / ')}
          </div>
        )}
      </div>
      {busy && (
        <span className="flash-busy">
          <Spinner />
        </span>
      )}
      {!shown ? (
        <div className="flash-actions">
          <button className="soft large" disabled={busy} onClick={() => choose('dont_know')}>
            Не знаю
          </button>
          <button className="primary large" disabled={busy} onClick={() => choose('know')}>
            Знаю
          </button>
        </div>
      ) : (
        <div className="flash-actions">
          {step.choice === 'know' && (
            <button className="danger large" disabled={busy} onClick={() => choose('mistake')}>
              Я ошибся
            </button>
          )}
          <button className="primary large" disabled={busy} onClick={() => choose('next')}>
            Дальше
          </button>
        </div>
      )}
    </div>
  )
}
export default function Study({
  step: s,
  plan,
  start,
  extra,
  streaks,
  next,
  submit,
  busy,
  back,
  choose,
}: {
  choose: (c: Choice) => void
  step: Step
  plan?: Packet
  start: (plan?: Packet) => void
  extra?: Packet['extra']
  streaks?: GoalCounts
  next: (intro?: number) => void
  submit: (p: Answer) => void
  busy: boolean
  back: () => void
}) {
  const position = s && s.kind !== 'summary' ? s : null
  const drilling = extra === 'today'
  const progress = goalProgress(streaks)
  const finished = progress.total > 0 && progress.total === progress.learned
  const today = plan?.options?.today
  return (
    <section className="study">
      <div className="progress-head">
        <button className="icon" aria-label="К началу" onClick={back} disabled={busy}>
          <ChevronLeft />
        </button>
        {drilling && position ? (
          <>
            <progress max={progress.target || 1} value={progress.correct} />
            <b>
              {progress.correct} / {progress.target}
            </b>
          </>
        ) : position ? (
          <>
            <progress max={position.target} value={position.done} />
            <b>
              {position.done} / {position.target}
            </b>
          </>
        ) : (
          <b>
            {drilling
              ? 'Выучить сегодня'
              : extra === 'personal'
                ? 'Свои слова'
                : extra === 'review'
                  ? 'Свободное повторение'
                  : extra === 'new'
                    ? 'Сверх плана'
                    : 'Занятие'}
          </b>
        )}
      </div>
      {drilling && position && (
        <p className="drill-hint">
          На сегодня · Закреплено {progress.learned} из {progress.total}. Нужно два верных ответа подряд.
        </p>
      )}
      <div className="panel study-card">
        {s?.kind === 'adult' && <Adult step={s} choose={choose} busy={busy} />}
        {s?.kind === 'intro' && (
          <div className="stack">
            <div className="center">
              <span className="pill yellow">
                <Star size={16} /> Новое {s.type === 'word' ? 'слово' : '· три формы'}
              </span>
            </div>
            <WordView word={s} />
            <button disabled={busy} onClick={() => next(s.intro_id)} className="primary large full">
              {busy ? (
                <Spinner />
              ) : (
                <>
                  Попробовать <ArrowRight />
                </>
              )}
            </button>
          </div>
        )}
        {s?.kind === 'question' && (
          <Recall key={s.question_id} question={s} submit={submit} busy={busy} />
        )}
        {s?.kind === 'feedback' && (
          <div className="stack">
            <FeedbackView step={s} />
            <button className="primary large" onClick={() => next()} disabled={busy}>
              {busy ? (
                <Spinner />
              ) : (
                <>
                  {s.remaining_in_session ? 'Дальше' : 'Итоги'} <ArrowRight />
                </>
              )}
            </button>
          </div>
        )}
        {s?.kind === 'summary' && (
          <div className="stack summary center">
            <div>
              <Bird />
              <h1>
                {drilling
                  ? finished && !today
                    ? 'Слова закреплены!'
                    : 'Ещё немного практики'
                  : 'Занятие завершено'}
              </h1>
              {drilling ? (
                <p>
                  Закреплено {progress.learned} из {progress.total} в этом подходе.{' '}
                  {finished
                    ? 'Все формы названы верно два раза подряд.'
                    : 'Продолжим с тех слов, которые ещё нужно повторить.'}
                </p>
              ) : (
                <p>
                  {s.words.length
                    ? (s.home.adult
                        ? 'По самооценке получилось вспомнить '
                        : 'Самостоятельно получилось вспомнить ') +
                      s.recalled +
                      ' из ' +
                      s.words.length +
                      '.'
                    : 'Сейчас нет заданий.'}
                </p>
              )}
            </div>
            {extra === 'review' && (
              <small>Если вспомнить слово раньше срока, балл и дата повтора сохранятся.</small>
            )}
            {!s.pending && (plan || s.home.available > 0) && (
              <div className="stack tight more-actions">
                {today && (
                  <button className="primary large" onClick={() => start(today)} disabled={busy}>
                    Учить сегодня
                  </button>
                )}
                <NewChoices plan={plan} start={start} busy={busy} />
                <button
                  className={today ? 'outline large' : 'primary large'}
                  onClick={() => start(plan)}
                  disabled={busy}
                >
                  {plan?.extra === 'review' ? <RotateCw /> : <ArrowRight />}
                  {plan?.extra === 'review'
                    ? 'Повторить ещё'
                    : plan?.extra === 'new'
                      ? 'Учить ещё'
                      : 'Ещё подход'}
                  {' · '}
                  {wordsText(plan ? wordCount(plan) : s.home.available)}
                </button>
                {plan?.alternative && (
                  <button className="soft large" disabled={busy} onClick={() => start(plan.alternative)}>
                    <RotateCw /> Повторить знакомые
                  </button>
                )}
              </div>
            )}
            {s.words.map((w) => (
              <div key={w.id} className="spread summary-word">
                <div className="row">
                  {w.ok ? <Check color="#128261" /> : <RotateCw color="#976222" />}
                  <b>{w.ru}</b>
                </div>
                {w.due && <small>Повтор {dateTime(w.due)}</small>}
              </div>
            ))}
            {s.pending && (
              <p role="status">
                Ответы сохранены на устройстве. Время повторов появится после синхронизации.
              </p>
            )}
            <button className="soft large" onClick={back}>
              На главную
            </button>
          </div>
        )}
      </div>
    </section>
  )
}
