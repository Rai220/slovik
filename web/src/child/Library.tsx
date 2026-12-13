import { useEffect, useState } from 'react'
import { ChevronRight, Flag, LockKeyhole, Plus, Search } from 'lucide-react'
import { dateTime, directionText, formNames, message, post, request } from '../api'
import { Dialog, Empty, Score, Spinner, Status } from '../shared'
import type { Assignment, Dictionary } from '../types'
import { WordView } from './Study'
import { MarkToday, NewChoices, TodayWords } from './TodayWords'
import type { Packet } from './pack'
import type { OfflineState } from './outbox'

export default function Library({
  state,
  plan,
  start,
  marking,
  setGoal,
  filter,
  choose,
  resumeToday,
  switchToGoals,
  add,
  locked,
  offline,
  resume,
  hint,
}: {
  state: OfflineState
  plan?: Packet
  start: (plan?: Packet) => void
  filter: string
  choose: (f: string) => void
  resumeToday: boolean
  switchToGoals: () => Promise<void>
  marking?: number
  setGoal: (id: number, enabled: boolean) => Promise<void>
  add: () => void
  locked: boolean
  offline: boolean
  resume: () => void
  hint: () => void
}) {
  const [expanded, toggleFilters] = useState(false)
  const [query, setQuery] = useState('')
  const [detail, show] = useState<Assignment>()
  const [loading, wait] = useState<number>()
  const [error, warn] = useState('')
  const [messageText, setText] = useState('')
  const [sent, mark] = useState(false)
  const [flag, report] = useState(false)
  const [drafts, setDrafts] = useState<Dictionary['drafts']>([])
  const [confirm, ask] = useState(false)
  const { home, words } = state
  useEffect(() => {
    show(undefined)
    if (!offline && !locked && home.drafts > 0)
      request<Dictionary>('words?limit=1&child_id=' + home.id)
        .then((r) => setDrafts(r.drafts))
        .catch(() => {})
  }, [locked, home.id, home.drafts, offline])
  async function open(id: number) {
    if (locked) {
      if (home.adult) resume()
      else ask(true)
      return
    }
    if (offline) {
      warn('Без связи доступны баллы. Для просмотра перевода нужен интернет.')
      return
    }
    warn('')
    wait(id)
    try {
      show(await post<Assignment>('personal/' + id + '/reveal'))
      mark(false)
      setText('')
      report(false)
    } catch (e) {
      warn(message(e))
    } finally {
      wait(undefined)
    }
  }
  async function issue() {
    if (!messageText.trim() || !detail) return
    try {
      await post('personal/flag', { assignment_id: detail.id, message: messageText })
      mark(true)
    } catch (e) {
      warn(message(e))
    }
  }
  const goals = home.today_goals || {}
  const personal = words.filter((w) => !w.required).length
  const counts: Record<string, number> = {
    Все: words.length,
    Новые: words.filter((w) => !w.introduced).length,
    'Добавлены мной': personal,
    Задано: words.length - personal,
    'На сегодня': Object.keys(goals).length,
  }
  const term = (s: string) => s.toLocaleLowerCase().replaceAll('ё', 'е').trim()
  function button(w: Assignment) {
    const streak = goals[w.id]
    return (
      <MarkToday
        streak={streak}
        loading={marking === w.id}
        disabled={offline || !!marking || (home.limit === 0 && !w.introduced && !streak)}
        change={() => {
          warn('')
          void setGoal(w.id, !streak).catch((e) => warn(message(e)))
        }}
      />
    )
  }
  const items = words.filter(
    (w) =>
      term(w.ru).includes(term(query)) &&
      (filter === 'Все' ||
        (filter === 'Учу' && w.score < 3 && w.introduced) ||
        (filter === 'Выучено' && w.score >= 3) ||
        (filter === 'Пора повторить' && w.cards.some((c) => c.ready)) ||
        (filter === 'Трудные' && w.cards.some((c) => c.failed)) ||
        (filter === 'Новые' && !w.introduced) ||
        (filter === 'На сегодня' && !!goals[w.id]) ||
        (filter === 'Задано' && w.required) ||
        (filter === 'Добавлены мной' && !w.required)),
  )
  return (
    <div className="stack library">
      <header className="spread wrap">
        <h1>Мои слова</h1>
        <button className="soft" onClick={add}>
          <Plus />
          Добавить слово
        </button>
      </header>
      <TodayWords
        goals={goals}
        start={start}
        plan={plan}
        busy={!!marking}
        active={home.ongoing}
        resume={resumeToday}
        switchToGoals={switchToGoals}
      />
      {locked ? (
        <section className="panel stack tight">
          <div className="row">
            <LockKeyhole size={21} />
            <b>Сейчас открыт вопрос</b>
          </div>
          <p>
            {home.adult
              ? 'Чтобы открыть перевод, закончи самопроверку.'
              : 'Баллы доступны. Чтобы посмотреть ответы, закончи задание или возьми подсказку.'}
          </p>
          <div className="actions">
            <button className="soft" onClick={resume}>
              Продолжить
            </button>
            {!home.adult && (
              <button className="subtle" onClick={() => ask(true)}>
                Подсказка
              </button>
            )}
          </div>
        </section>
      ) : (
        <small>
          Отметь слова для тренировки. Нажатие на само слово откроет перевод и начнёт отсчёт перерыва
          заново.
        </small>
      )}
      {home.drafts > 0 && (
        <details className="panel drafts">
          <summary>Нужен перевод или проверка · {home.drafts}</summary>
          {!locked && !offline ? (
            drafts.map((d) => <p key={d.id}>{d.en}</p>)
          ) : (
            <p>Список откроется после синхронизации и завершения вопроса.</p>
          )}
        </details>
      )}
      {words.length ? (
        <>
          <label className="search">
            <Search />
            <input
              type="search"
              placeholder="Найти по русскому значению"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <div className="pills">
            {[
              'Все',
              'Новые',
              'На сегодня',
              'Добавлены мной',
              'Задано',
              ...(expanded ? ['Учу', 'Выучено', 'Пора повторить', 'Трудные'] : []),
            ].map((f) => (
              <button key={f} aria-pressed={filter === f} onClick={() => choose(f)}>
                {f}
                {f in counts && <span>{counts[f]}</span>}
              </button>
            ))}
            <button
              aria-expanded={expanded}
              onClick={() => {
                if (expanded && !(filter in counts)) choose('Все')
                toggleFilters(!expanded)
              }}
            >
              {expanded ? 'Скрыть' : 'Ещё'}
            </button>
          </div>
          {(filter === 'Добавлены мной' || filter === 'Новые') && (
            <NewChoices
              start={start}
              plan={plan}
              busy={!!marking}
              personalOnly={filter === 'Добавлены мной'}
            />
          )}
          {offline && (
            <small>
              Для изменения списка на сегодня нужно подключение. Загруженный подход доступен без сети.
            </small>
          )}
          <Status text={error} />
          <div className="panel word-list">
            {items.map((w) => (
              <div key={w.id} className="library-entry">
                <button
                  className="word-row"
                  disabled={!!loading || !!marking}
                  onClick={() => open(w.id)}
                >
                  <div className="grow">
                    <strong>{w.ru}</strong>
                    <small>
                      {!w.required ? 'Добавлено мной' : 'Задано'}
                      {w.type === 'irregular_verb' ? ' · Глагол' : ''}
                      {w.cards.some((f) => f.ready) ? ' · Пора повторить' : ''}
                    </small>
                  </div>
                  <Score value={w.score} label={w.label} />
                  {loading === w.id ? <Spinner /> : locked ? <LockKeyhole /> : <ChevronRight />}
                </button>
                {button(w)}
              </div>
            ))}
            {!items.length && <p className="center">Подходящих слов пока нет</p>}
          </div>
        </>
      ) : (
        <Empty title="Здесь будут твои слова">
          <p>Добавь первое слово или попроси родителя прислать список.</p>
        </Empty>
      )}
      {confirm && (
        <Dialog title="Взять подсказку?" close={() => ask(false)}>
          <div className="stack">
            <p>
              Мы покажем ответ и закроем текущий вопрос. Балл этой формы станет 0. Остальные формы
              сохранят свои баллы.
            </p>
            <button className="primary" onClick={resume}>
              Вернуться к заданию
            </button>
            <button
              className="soft"
              onClick={() => {
                ask(false)
                hint()
              }}
            >
              Открыть ответ
            </button>
          </div>
        </Dialog>
      )}
      {detail && !locked && (
        <Dialog title="Карточка слова" close={() => show(undefined)}>
          <div className="stack">
            <WordView word={detail} />
            {button(detail)}
            {detail.cards.map((c) => (
              <div className="spread wrap" key={c.form + c.direction}>
                <div>
                  <b>
                    {formNames[c.form]} {directionText[c.direction]}
                  </b>
                  <p className="small">
                    {c.due
                      ? (c.ready ? 'Пора проверить · ' : 'Повтор · ') + dateTime(c.due)
                      : 'До первого занятия'}
                  </p>
                </div>
                <Score value={c.score} label={c.label} />
              </div>
            ))}
            {sent ? (
              <Status good text="Отправлено родителю" />
            ) : flag ? (
              <>
                <label>
                  Что нужно исправить?
                  <textarea
                    maxLength={500}
                    value={messageText}
                    onChange={(e) => setText(e.target.value)}
                  />
                </label>
                <button className="soft" disabled={!messageText.trim()} onClick={issue}>
                  Отправить
                </button>
              </>
            ) : (
              <button className="subtle" onClick={() => report(true)}>
                <Flag />
                Сообщить об ошибке
              </button>
            )}
            <Status text={error} />
          </div>
        </Dialog>
      )}
    </div>
  )
}
