import { useEffect, useState } from 'react'
import { ChevronDown, ChevronRight, Clock3, Filter, Mic, Search } from 'lucide-react'
import { dateTime, directionText, results, shiftDay } from '../api'
import type { Profile, Report, ReportWord } from '../types'
import { Score } from '../shared'
import { Avatar } from './Profiles'
import { Oral } from './Details'

export type FilterState = {
  period: 'today' | 'week' | 'month' | 'custom'
  from: string
  to: string
  source: string
  type: string
  set_name: string
}
export const makeFilters = (today: string): FilterState => ({
  period: 'today',
  from: today,
  to: today,
  source: 'all',
  type: 'all',
  set_name: '',
})
export function dates(f: FilterState, today: string) {
  return {
    from:
      f.period === 'custom'
        ? f.from
        : shiftDay(today, f.period === 'week' ? -6 : f.period === 'month' ? -29 : 0),
    to: f.period === 'custom' ? f.to : today,
  }
}
export function timeLabel(seconds: number) {
  return seconds >= 60 ? Math.floor(seconds / 60) + ' мин ' + (seconds % 60) + ' с' : seconds + ' с'
}
export type Detail = (r: Report, w: ReportWord) => void
export type Metric =
  | 'dictionary'
  | 'checked'
  | 'attempts'
  | 'first'
  | 'due'
  | 'learned'
  | 'month'
  | 'first_learned'
  | 'difficult'
  | 'correct'
  | 'wrong'
  | 'hint'
  | 'dont_know'
  | 'time'
  | 'personal'
  | 'required'
function graphDays(r: Report) {
  const n = Math.min(30, 1 + Math.round((Date.parse(r.to) - Date.parse(r.from)) / 86400000))
  return Array.from({ length: n }, (_, i) => shiftDay(r.to, i - n + 1))
}
function Activity({ report: r, select }: { report: Report; select: (d: string) => void }) {
  const days = graphDays(r)
  const max = Math.max(1, ...days.map((day) => r.daily[day]?.attempts || 0))
  if (days.length < 2) return null
  return (
    <div className="activity">
      <div className="spread">
        <b>Попытки по дням</b>
        {days.length === 30 && <small>Последние 30 дней</small>}
      </div>
      <div className="bars">
        {days.map((day) => {
          const value = r.daily[day]
          return (
            <button
              aria-label={day + ' · попыток ' + (value?.attempts || 0)}
              title={day}
              key={day}
              onClick={() => select(day)}
            >
              <span>{value?.attempts || '–'}</span>
              <i style={{ height: Math.max(3, ((value?.attempts ?? 0) * 65) / max) }}>
                <em style={{ height: (value ? value.correct / value.attempts : 0) * 100 + '%' }} />
              </i>
              <small>
                {day.slice(8)}.{day.slice(5, 7)}
              </small>
            </button>
          )
        })}
      </div>
      <small>Зелёным отмечены верные ответы. Выберите день, чтобы открыть его отдельно.</small>
    </div>
  )
}
export function WordList({
  words,
  click,
  showStats = false,
}: {
  words: ReportWord[]
  click: (word: ReportWord) => void
  showStats?: boolean
}) {
  const [search, query] = useState('')
  const filtered = words.filter((w) =>
    (w.en + ' ' + w.ru + ' ' + w.sets.join(' ')).toLowerCase().includes(search.trim().toLowerCase()),
  )
  return (
    <div className="stack tight">
      {words.length > 6 && (
        <label className="search">
          <Search />
          <input
            value={search}
            onChange={(e) => query(e.target.value)}
            placeholder="Английский, перевод или набор"
          />
        </label>
      )}
      <div className="progress-words">
        {filtered.map((w) => (
          <button key={w.id} className="report-word" onClick={() => click(w)}>
            <div className="spread">
              <div className="grow">
                <strong>{w.en}</strong>
                <p>{w.ru}</p>
              </div>
              <Score value={w.score} label={w.label} />
              <ChevronRight />
            </div>
            {(w.type === 'irregular_verb' || w.cards.length > 1) && (
              <div className="actions forms">
                {w.cards.map((c) => (
                  <small key={c.form + c.direction} className={c.failed ? 'missed' : ''}>
                    {c.form === 'word' ? '' : c.form.toUpperCase() + ' · ' + w.forms[c.form].join('/')}{' '}
                    {directionText[c.direction]} <b>{c.score}/4</b>
                  </small>
                ))}
              </div>
            )}
            {showStats && (
              <small className="attempt-line">
                {w.first === null
                  ? 'Нет попыток'
                  : 'С первого раза · ' +
                    (w.first
                      ? 'Да'
                      : 'Нет ' +
                        w.missed
                          .filter((k) => k !== 'word')
                          .map((k) => k.replace('en_ru', 'EN → RU').replace('ru_en', 'RU → EN'))
                          .join(', ')
                          .toUpperCase())}
                {w.attempts > 0 && (
                  <>
                    {' '}
                    · Верно {w.counts.correct} · Ошибок {w.counts.wrong} · Не знаю {w.counts.dont_know} ·
                    Подсказок {w.counts.hint}
                  </>
                )}
              </small>
            )}
            <small>
              {!w.active
                ? 'В архиве'
                : w.source === 'child'
                  ? 'Добавлено самостоятельно'
                  : w.source === 'hermes'
                    ? 'Задано через Hermes'
                    : 'Задано родителем'}
              {w.sets.length ? ' · ' + w.sets.join(', ') : ''}
              {w.active && w.due
                ? ' · ' + (w.due_cards ? 'Пора проверить' : 'Повтор') + ' ' + dateTime(w.due)
                : ''}
            </small>
          </button>
        ))}
        {!filtered.length && <p className="center">Нет подходящих слов</p>}
      </div>
    </div>
  )
}
function Drilldown({
  r,
  child,
  open,
  initial,
  saved,
  day,
}: {
  r: Report
  child: Profile
  open: Detail
  initial: Metric
  saved: () => void
  day: (d: string) => void
}) {
  const [metric, choose] = useState<Metric>(initial)
  const [oral, show] = useState(false)
  useEffect(() => choose(initial), [initial])
  const metrics: {
    id: Metric
    label: string
    value: string | number
    note?: string
    match: (w: ReportWord) => boolean
  }[] = [
    { id: 'dictionary', label: 'В словаре', value: r.dictionary, match: (w) => w.active },
    { id: 'checked', label: 'Проверено слов', value: r.checked, match: (w) => w.attempts > 0 },
    {
      id: 'first',
      label: 'С первого раза',
      value: r.first_total ? r.first_correct + ' из ' + r.first_total : 'Нет попыток',
      match: (w) => w.attempts > 0,
    },
    { id: 'attempts', label: 'Всего попыток', value: r.attempts, match: (w) => w.attempts > 0 },
    { id: 'learned', label: 'Выучено сейчас', value: r.learned, match: (w) => w.active && w.score >= 3 },
    {
      id: 'month',
      label: 'Помнит через месяц',
      value: r.month,
      match: (w) => w.active && w.score === 4,
    },
    {
      id: 'first_learned',
      label: 'Впервые выучено',
      value: r.first_learned,
      match: (w) => w.first_learned,
    },
    {
      id: 'due',
      label: 'Пора повторить',
      value: r.due,
      note: 'Карточек · ' + r.due_cards,
      match: (w) => w.due_cards > 0,
    },
    { id: 'time', label: 'Время ≈', value: timeLabel(r.seconds), match: (w) => w.attempts > 0 },
    {
      id: 'difficult',
      label: 'Трудные формы',
      value: r.difficult.length,
      match: (w) => r.difficult.some((d) => d.id === w.id),
    },
    { id: 'required', label: 'Обязательных', value: r.required, match: (w) => w.active && w.required },
    { id: 'personal', label: 'Своих слов', value: r.personal, match: (w) => w.active && !w.required },
    ...(['correct', 'wrong', 'dont_know', 'hint'] as const).map((key) => ({
      id: key,
      label: results[key],
      value: r.counts[key],
      match: (w: ReportWord) => w.counts[key] > 0,
    })),
  ]
  const filter = metrics.find((m) => m.id === metric)!
  const rows = r.words.filter(filter.match)
  function view(id: Metric) {
    choose(id)
    setTimeout(
      () =>
        document
          .getElementById('drill-' + r.child_id)
          ?.scrollIntoView({ block: 'start', behavior: 'smooth' }),
      35,
    )
  }
  return (
    <section className="panel report-panel stack">
      <div className="spread wrap">
        <div className="row">
          <Avatar person={child} />
          <h2>{r.name}</h2>
        </div>
        <button className="soft" onClick={() => show(true)}>
          <Mic />
          Устная проверка
        </button>
      </div>
      {r.adult && <p className="pill blue">Взрослый режим · Самооценки в двух направлениях</p>}
      <div className="metric-grid">
        {metrics.slice(0, 12).map((m) => (
          <button key={m.id} aria-pressed={metric === m.id} onClick={() => view(m.id)}>
            <small>{m.label}</small>
            <strong className={m.value === 'Нет попыток' ? 'no-results' : ''}>{m.value}</strong>
            {m.note && <small>{m.note}</small>}
          </button>
        ))}
      </div>
      <div className="pills">
        {metrics.slice(12).map((m) => (
          <button key={m.id} aria-pressed={metric === m.id} onClick={() => view(m.id)}>
            {m.label} · {m.value}
          </button>
        ))}
      </div>
      <div className="row muted">
        <Clock3 size={19} />
        <small>Время приблизительное. Учитывается до 60 секунд на вопрос.</small>
      </div>
      <Activity report={r} select={day} />
      <div id={'drill-' + r.child_id} className="drill">
        <h3>{filter.label}</h3>
        {metric === 'first' && <p>По первой попытке каждой проверенной формы за выбранный период.</p>}
      </div>
      {metric === 'difficult' ? (
        r.difficult.length ? (
          r.difficult.map((d) => (
            <button
              key={d.id + d.form + d.direction}
              className="outline difficulty"
              onClick={() =>
                open(
                  r,
                  r.words.find((w) => w.id === d.id)!,
                )
              }
            >
              <span className="grow">
                <b>
                  {d.en} ·{' '}
                  {d.form === 'word'
                    ? directionText[d.direction] || 'Слово'
                    : d.form.toUpperCase() + ' ' + directionText[d.direction]}{' '}
                  · {d.score}/4
                </b>
                <small>
                  {d.answers.join(' / ')} · Неудач {d.failures} из {d.attempts}
                </small>
                <small>
                  {d.last_miss ? 'Последний ввод «' + d.last_miss + '» · ' : ''}Ошибок {d.counts.wrong} ·
                  Подсказок {d.counts.hint} · Не знаю {d.counts.dont_know}
                </small>
              </span>
              <ChevronRight />
            </button>
          ))
        ) : (
          <p>Нет трудных форм</p>
        )
      ) : rows.length ? (
        <WordList words={rows} click={(word) => open(r, word)} showStats />
      ) : (
        <p>{r.attempts ? 'Нет подходящих слов' : 'Нет попыток'}</p>
      )}
      {oral && <Oral child={child} close={() => show(false)} saved={saved} />}
    </section>
  )
}
export function Progress({
  reports,
  profiles,
  today,
  filters: f,
  set,
  open,
  saved,
  initial,
  focus,
  sets,
}: {
  reports: Report[]
  profiles: Profile[]
  today: string
  filters: FilterState
  set: (f: FilterState) => void
  open: Detail
  saved: () => void
  initial: Metric
  focus: (id: number) => void
  sets: string[]
}) {
  const choices = ['Сегодня', '7 дней', '30 дней', 'Свои даты']
  const dateRange = dates(f, today)
  const first = reports[0]
  return (
    <div className="stack">
      <section className="panel stack tight filters">
        <div className="segments">
          {(['today', 'week', 'month', 'custom'] as const).map((v, i) => (
            <button key={v} aria-pressed={f.period === v} onClick={() => set({ ...f, period: v })}>
              {choices[i]}
            </button>
          ))}
        </div>
        {f.period === 'custom' && (
          <div className="grid2">
            <label>
              С<input value={f.from} type="date" onChange={(e) => set({ ...f, from: e.target.value })} />
            </label>
            <label>
              По
              <input value={f.to} type="date" onChange={(e) => set({ ...f, to: e.target.value })} />
            </label>
          </div>
        )}
        <details
          className="extra"
          open={f.type !== 'all' || f.source !== 'all' || f.set_name !== '' || undefined}
        >
          <summary>
            <Filter />
            Фильтры <ChevronDown />
          </summary>
          <div className="grid3">
            <label>
              Набор
              <select value={f.set_name} onChange={(e) => set({ ...f, set_name: e.target.value })}>
                <option value="">Все наборы</option>
                {[...new Set([...sets, f.set_name].filter(Boolean))].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label>
              Источник
              <select value={f.source} onChange={(e) => set({ ...f, source: e.target.value })}>
                <option value="all">Все</option>
                <option value="required">Обязательные</option>
                <option value="parent">Родитель</option>
                <option value="hermes">Hermes</option>
                <option value="personal">Добавлено самим</option>
              </select>
            </label>
            <label>
              Тип
              <select value={f.type} onChange={(e) => set({ ...f, type: e.target.value })}>
                <option value="all">Все</option>
                <option value="word">Слова</option>
                <option value="irregular_verb">Глаголы</option>
              </select>
            </label>
          </div>
        </details>
        <small>
          {dateRange.from.split('-').reverse().join('.')} — {dateRange.to.split('-').reverse().join('.')}{' '}
          · {first?.timezone}
        </small>
      </section>
      {reports.length > 1 && (
        <section className="panel stack tight">
          <h2>Семья</h2>
          {reports.map((r) => (
            <button key={r.child_id} className="summary-line outline" onClick={() => focus(r.child_id)}>
              <b>{r.name}</b>
              <span>
                {r.checked} слов · {r.attempts} попыток
              </span>
              <span>
                {r.first_total
                  ? r.first_correct + ' из ' + r.first_total + ' с первого раза'
                  : 'Нет попыток'}
              </span>
              <ChevronRight />
            </button>
          ))}
          <small>
            Уникальных статей в активных словарях —{' '}
            {
              new Set(reports.flatMap((r) => r.words.filter((w) => w.active).map((w) => w.entry_id)))
                .size
            }
            . Пар «ребёнок + слово» — {reports.reduce((s, r) => s + r.dictionary, 0)}.
          </small>
        </section>
      )}
      {reports.map((r) => {
        const kid = profiles.find((p) => p.id === r.child_id)
        return kid ? (
          <Drilldown
            key={kid.id}
            r={r}
            child={kid}
            open={open}
            initial={initial}
            saved={saved}
            day={(d) => set({ ...f, period: 'custom', from: d, to: d })}
          />
        ) : null
      })}
    </div>
  )
}
