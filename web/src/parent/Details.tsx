import { useEffect, useState } from 'react'
import { Archive, Check, ChevronDown, ClipboardList, Eye, PencilLine, Send } from 'lucide-react'
import { dateTime, directionText, formNames, message, post, request, results } from '../api'
import type { Attempt, ListResult, Profile, ReportWord, Word } from '../types'
import { AudioButton, Dialog, Score, Spinner, Status } from '../shared'
import { convert, WordFields } from '../word'

export function EditEntry({
  id,
  initial,
  saved,
  close,
}: {
  id: number
  initial: Word
  saved: () => void
  close: () => void
}) {
  const [w, update] = useState(() => convert(initial))
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  async function submit() {
    wait(true)
    warn('')
    try {
      await post('entries/' + id, convert(w))
      saved()
      close()
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <Dialog title="Исправить статью" close={close}>
      <div className="stack">
        <div className="tip">
          Изменения будут видны всем, кому назначена эта статья. Если исправить ответ, эту форму придётся
          проверить снова.
        </div>
        <WordFields word={w} edit change={update} />
        <Status text={error} />
        <button className="primary" disabled={busy} onClick={submit}>
          {busy ? (
            <Spinner />
          ) : (
            <>
              <Check />
              Сохранить изменения
            </>
          )}
        </button>
      </div>
    </Dialog>
  )
}
export function WordModal({
  word: w,
  child,
  from,
  to,
  close,
  saved,
  assign,
}: {
  word: ReportWord
  child: Profile
  from: string
  to: string
  close: () => void
  saved: () => void
  assign: () => void
}) {
  const [history, fill] = useState<Attempt[]>([])
  const [total, setTotal] = useState(0)
  const [page, change] = useState(1)
  const [busy, wait] = useState(false)
  const [archive, confirm] = useState(false)
  const [editing, edit] = useState(false)
  const [error, warn] = useState('')
  const [all, toggle] = useState(false)
  useEffect(() => {
    let active = true
    wait(true)
    const query = new URLSearchParams({
      child_id: String(child.id),
      assignment_id: String(w.id),
      from: all ? '2000-01-01' : from,
      to: all ? '2099-12-31' : to,
      page: String(page),
      limit: '20',
    })
    request<ListResult<Attempt>>('attempts?' + query)
      .then((d) => {
        if (!active) return
        fill((old) => (page === 1 ? d.items : [...old, ...d.items]))
        setTotal(d.total)
      })
      .catch((e) => warn(message(e)))
      .finally(() => {
        if (active) wait(false)
      })
    return () => {
      active = false
    }
  }, [child.id, w.id, from, to, page, all])
  async function archiveWord() {
    try {
      await post('assignments/' + w.id + '/active', { active: !w.active })
      saved()
      close()
    } catch (e) {
      warn(message(e))
      confirm(false)
    }
  }
  if (editing)
    return (
      <EditEntry
        id={w.entry_id}
        initial={w}
        close={() => edit(false)}
        saved={() => {
          saved()
          close()
        }}
      />
    )
  return (
    <Dialog title={child.name + ' · ' + w.en} close={close}>
      <div className="stack">
        <div className="spread wrap">
          <div>
            <h2>{w.ru}</h2>
            <small>
              {w.required ? 'Обязательное' : 'Добавлено ребёнком'}
              {w.sets.length ? ' · ' + w.sets.join(' · ') : ''}
            </small>
          </div>
          <Score value={w.score} label={w.label} />
        </div>
        {w.cards.map((c) => (
          <div key={c.form + c.direction} className="card-line">
            <div className="spread">
              <strong>
                {formNames[c.form]} {directionText[c.direction]}
              </strong>
              <Score value={c.score} label={c.label} />
            </div>
            <div className="row">
              <b lang="en">{w.forms[c.form].join(' / ')}</b>
              <AudioButton text={w.forms[c.form][0]} />
            </div>
            <small>
              Максимум {c.best}/4{' '}
              {c.due
                ? ' · ' + (c.ready ? 'Пора проверить' : 'Повтор') + ' ' + dateTime(c.due)
                : ' · Ещё нет попыток'}
            </small>
          </div>
        ))}
        {w.example && <p lang="en">{w.example}</p>}
        <div className="actions">
          <button className="soft" onClick={() => edit(true)}>
            <PencilLine />
            Исправить
          </button>
          <button className="soft" onClick={assign}>
            <Send />
            Назначить
          </button>
          <button className="outline" onClick={() => confirm(true)}>
            <Archive />
            {w.active ? 'В архив' : 'Вернуть'}
          </button>
        </div>
        {archive && (
          <div className="stack tight tip-box">
            <p>
              {w.active
                ? 'Убрать из очереди для профиля «' + child.name + '»? История сохранится.'
                : 'Снова назначить слово?'}
            </p>
            <div className="grid2">
              <button className="outline" onClick={() => confirm(false)}>
                Отмена
              </button>
              <button className="primary" onClick={archiveWord}>
                Подтвердить
              </button>
            </div>
          </div>
        )}
        <div className="spread wrap">
          <h3>История ответов</h3>
          <button
            className="subtle"
            onClick={() => {
              toggle(!all)
              change(1)
            }}
          >
            {all ? 'За выбранные даты' : 'За всё время'}
          </button>
        </div>
        {!all && (
          <small>
            {from.split('-').reverse().join('.')} — {to.split('-').reverse().join('.')}
          </small>
        )}
        <Status text={error} />
        {!busy && !history.length && <p>Нет попыток</p>}
        {history.map((a) => (
          <article className={'event ' + (a.result === 'correct' ? 'right' : 'miss')} key={a.id}>
            <div className="spread wrap">
              <b>
                {results[a.result]} ·{' '}
                {a.direction === 'written' ? a.form.toUpperCase() : directionText[a.direction]}
              </b>
              <small>{dateTime(a.at)}</small>
            </div>
            {a.extra && (
              <small className="pill blue">
                {a.extra === 'review'
                  ? 'Свободное повторение'
                  : a.extra === 'personal'
                    ? 'Свои слова'
                    : a.extra === 'today'
                      ? 'Выучить сегодня'
                      : 'Сверх плана'}
              </small>
            )}
            <p>
              {a.prompt}
              {a.gap ? ' · ' + a.gap : ''}
            </p>
            <dl>
              <div>
                <dt>{a.direction === 'written' ? 'Ввод' : 'Самооценка'}</dt>
                <dd>
                  {a.direction === 'written'
                    ? a.answer || '—'
                    : a.action === 'self_error'
                      ? 'Знаю → Я ошибся'
                      : a.choice === 'know'
                        ? 'Знаю'
                        : 'Не знаю'}
                </dd>
              </div>
              <div>
                <dt>{a.direction === 'written' ? 'Допустимо' : 'Перевод'}</dt>
                <dd>{a.answers.join(' / ')}</dd>
              </div>
              <div>
                <dt>Балл</dt>
                <dd>
                  {a.before} → {a.after}
                </dd>
              </div>
              <div>
                <dt>Повтор</dt>
                <dd>{dateTime(a.due)}</dd>
              </div>
            </dl>
            <small>
              {a.offline ? 'Синхронизировано после работы без сети' : 'Около ' + a.seconds + ' сек.'}
            </small>
          </article>
        ))}
        {busy ? (
          <Spinner />
        ) : (
          history.length < total && (
            <button className="soft" onClick={() => change(page + 1)}>
              Ещё ответы
            </button>
          )
        )}
      </div>
    </Dialog>
  )
}
type CheckItem = { id: number; form: string; ru: string; gap: string; answers: string[] }
type Challenge = { id: number; items: CheckItem[] }
type Outcome = 'yes' | 'no' | 'skip'
type OralHistory = Challenge & {
  finished: string
  results: { correct: number; asked: number; outcomes: Record<string, Outcome> }
}
const options = [
  ['yes', 'Вспомнил'],
  ['no', 'Не вспомнил'],
  ['skip', 'Не спрашивал'],
] as const
export function Oral({ child, close, saved }: { child: Profile; close: () => void; saved: () => void }) {
  const [check, fill] = useState<Challenge>()
  const [history, setHistory] = useState<OralHistory[]>([])
  const [answers, mark] = useState<Record<string, Outcome>>({})
  const [error, warn] = useState('')
  const [busy, wait] = useState(false)
  const [done, finish] = useState<OralHistory['results']>()
  const url = 'children/' + child.id + '/oral'
  useEffect(() => {
    request<OralHistory[]>(url)
      .then(setHistory)
      .catch((e) => warn(message(e)))
  }, [url])
  async function start() {
    wait(true)
    warn('')
    try {
      const quiz = await post<Challenge>(url)
      fill(quiz)
      mark(Object.fromEntries(quiz.items.map((c) => [c.id, 'skip'])))
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  async function commit() {
    if (!check) return
    wait(true)
    warn('')
    try {
      finish(await post<OralHistory['results']>('oral/' + check.id, { results: answers }))
      saved()
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <Dialog title="Устная проверка" close={close}>
      <div className="stack">
        <p>
          <b>{child.name}</b> · До 10 случайных выученных слов. Пропуски не влияют на результат.
        </p>
        {done ? (
          <>
            <Status
              good
              text={
                done.asked
                  ? 'Вспомнил ' +
                    done.correct +
                    ' из ' +
                    done.asked +
                    '. Недостающие формы вернулись на письменное повторение.'
                  : 'Все вопросы пропущены. Проверка сохранена.'
              }
            />
            <button className="primary" onClick={close}>
              Готово
            </button>
          </>
        ) : !check ? (
          <>
            <button className="primary" disabled={busy} onClick={start}>
              <ClipboardList />
              Подобрать слова
            </button>
            {!!history.length && <h3>Предыдущие проверки</h3>}
            {history.map((r) => (
              <details key={r.id}>
                <summary>
                  {dateTime(r.finished)} ·{' '}
                  {r.results.asked ? r.results.correct + ' из ' + r.results.asked : 'Без ответов'}
                  <ChevronDown />
                </summary>
                {r.items.map((i) => (
                  <p key={i.id}>
                    {i.answers.join(' / ')} · {i.form.toUpperCase()} ·{' '}
                    {options.find((o) => o[0] === r.results.outcomes[i.id])?.[1]}
                  </p>
                ))}
              </details>
            ))}
          </>
        ) : !check.items.length ? (
          <p>Пока нет выученных слов. Здесь появятся слова с баллом 3 и выше.</p>
        ) : (
          <>
            {check.items.map((i) => (
              <section className="card-line stack tight" key={i.id}>
                <small>{formNames[i.form]}</small>
                <h3>{i.ru}</h3>
                {i.gap && <p>{i.gap}</p>}
                <details>
                  <summary>
                    <Eye />
                    Ответ
                    <ChevronDown />
                  </summary>
                  <b>{i.answers.join(' / ')}</b>
                </details>
                <div className="segments">
                  {options.map(([id, name]) => (
                    <button
                      key={id}
                      aria-pressed={answers[i.id] === id}
                      onClick={() => mark({ ...answers, [i.id]: id })}
                    >
                      {name}
                    </button>
                  ))}
                </div>
              </section>
            ))}
            <button className="primary" disabled={busy} onClick={commit}>
              Сохранить проверку
            </button>
          </>
        )}
        <Status text={error} />
      </div>
    </Dialog>
  )
}
