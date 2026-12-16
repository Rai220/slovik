import { useEffect, useRef, useState } from 'react'
import {
  Bell,
  BookCopy,
  BookOpen,
  ChartNoAxesColumn,
  Check,
  ChevronRight,
  House,
  KeyRound,
  LibraryBig,
  LockKeyhole,
  MailOpen,
  PencilLine,
  Plus,
  RefreshCw,
  Settings2,
  UserRoundPlus,
} from 'lucide-react'
import { dateTime, message, nowDate, post, request, setZone, type Login } from '../api'
import { checkUpdate, UpdateButton } from '../updates'
import { Bird, Brand, Dialog, Empty, Spinner, Status } from '../shared'
import type { Notice, Profile, Report, ReportWord } from '../types'
import { Access, Avatar, ProfileDialog, type Family } from './Profiles'
import Import, { type Plan } from './Import'
import { makeFilters, Progress, WordList, type FilterState, type Metric } from './Progress'
import { EditEntry, WordModal } from './Details'
import './parent.css'

const nav = [
  { id: 'home', title: 'Семья', icon: House },
  { id: 'library', title: 'Словарь', icon: BookOpen },
  { id: 'progress', title: 'Прогресс', icon: ChartNoAxesColumn },
  { id: 'access', title: 'Доступ', icon: LockKeyhole },
] as const
type Tab = (typeof nav)[number]['id']
type Pair = { report: Report; word: ReportWord }
type Dashboard = {
  family: Family
  reports: Report[]
  sets: string[]
  revision?: string
  articles?: Record<string, Partial<ReportWord>>
}
function expand(data: Dashboard) {
  const { articles, ...rest } = data
  if (!articles) return rest
  return {
    ...rest,
    reports: rest.reports.map((r) => ({
      ...r,
      words: r.words.map((w) => ({ ...articles[String(w.entry_id)], ...w })),
    })),
  }
}
const linked = location.hash.startsWith('#progress?')
  ? new URLSearchParams(location.hash.split('?')[1])
  : null

function Inbox({
  family,
  close,
  refresh,
  complete,
}: {
  family: Family
  close: () => void
  refresh: () => void
  complete: (notice: Notice) => void
}) {
  const [edit, show] = useState<Notice>()
  const [error, warn] = useState('')
  async function resolve(n: Notice) {
    try {
      await post('inbox/' + n.id + '/resolve')
      refresh()
    } catch (e) {
      warn(message(e))
    }
  }
  if (edit && edit.word)
    return (
      <EditEntry
        id={edit.entry_id}
        initial={edit.word}
        saved={() => {
          void resolve(edit)
        }}
        close={() => show(undefined)}
      />
    )
  const types = {
    added: 'Добавлено самостоятельно',
    error: 'Замечание к слову',
    draft: 'Нужен перевод',
    review: 'Проверить значение',
  }
  return (
    <Dialog title="От детей" close={close}>
      <div className="stack">
        <Status text={error} />
        {!family.inbox.length && (
          <Empty title="Всё разобрано">
            <p>Здесь появляются новые слова детей и просьбы проверить перевод.</p>
          </Empty>
        )}
        {family.inbox.map((n) => (
          <article key={n.id} className="card-line stack tight">
            <div className="spread wrap">
              <b>{family.profiles.find((c) => c.id === n.child_id)?.name}</b>
              <small>{dateTime(n.created)}</small>
            </div>
            <small>{types[n.kind]}</small>
            <h3>
              {n.data.en ?? n.word?.en} {n.data.ru || n.word?.ru ? '· ' + (n.data.ru || n.word?.ru) : ''}
            </h3>
            {n.data.message && <p>{n.data.message}</p>}
            <div className="actions">
              {['draft', 'review'].includes(n.kind) ? (
                <button className="primary" onClick={() => complete(n)}>
                  <PencilLine />
                  Дополнить
                </button>
              ) : (
                <button className="soft" onClick={() => show(n)}>
                  <PencilLine />
                  Исправить
                </button>
              )}
              <button className="outline" onClick={() => resolve(n)}>
                <Check />
                {n.kind === 'added' ? 'Прочитано' : 'Закрыть запрос'}
              </button>
            </div>
          </article>
        ))}
      </div>
    </Dialog>
  )
}
function ProfileCard({
  child,
  report: r,
  settings,
  connect,
  progress,
  add,
}: {
  child: Profile
  report?: Report
  settings: () => void
  connect: () => void
  progress: (metric: Metric) => void
  add: () => void
}) {
  return (
    <section className="panel person stack">
      <div className="spread">
        <div className="row">
          <Avatar person={child} />
          <div>
            <h2>{child.name}</h2>
            <small>
              {child.adult ? 'Самопроверка · ' : ''}
              {r
                ? r.last
                  ? 'Сегодня в ' + dateTime(r.last, false)
                  : 'Сегодня нет попыток'
                : 'Обновляем…'}
            </small>
          </div>
        </div>
        <button
          className="icon outline"
          aria-label={'Настройки профиля ' + child.name}
          onClick={settings}
        >
          <Settings2 />
        </button>
      </div>
      <div className="person-metrics">
        {r ? (
          <>
            <button onClick={() => progress('checked')}>
              <b>{r.checked}</b>
              <small>Проверено</small>
            </button>
            <button onClick={() => progress('first')}>
              <b>{r.first_total ? r.first_correct + ' из ' + r.first_total : '—'}</b>
              <small>Сразу верно</small>
            </button>
            <button onClick={() => progress('due')}>
              <b>{r.due}</b>
              <small>Повторить</small>
            </button>
          </>
        ) : (
          <Spinner />
        )}
      </div>
      <button className="person-bar" onClick={() => progress('learned')}>
        <span className="spread">
          <span>Выучено</span>
          <b>{r ? r.learned + ' из ' + r.dictionary : '…'}</b>
        </span>
        <progress value={r?.learned ?? 0} max={r?.dictionary || 1} />
      </button>
      <div className="actions">
        <button className="soft grow" onClick={connect}>
          <KeyRound />
          Код входа
        </button>
        <button className="subtle grow" onClick={() => progress('checked')}>
          Прогресс <ChevronRight />
        </button>
      </div>
      <button className="outline" onClick={add}>
        <Plus />
        Добавить слова
      </button>
    </section>
  )
}
export default function Parent({ session }: { session: Login }) {
  const [family, setFamily] = useState<Family>()
  const [reports, setReports] = useState<Report[]>([])
  const [reportView, setReportView] = useState<Tab>()
  const [tab, change] = useState<Tab>(linked ? 'progress' : 'home')
  const [selected, choose] = useState(Number(linked?.get('child')) || 0)
  const [filters, setFilters] = useState<FilterState>(() => {
    const from = linked?.get('from'),
      to = linked?.get('to')
    return from && to && /^\d{4}-\d\d-\d\d$/.test(from) && /^\d{4}-\d\d-\d\d$/.test(to)
      ? { ...makeFilters(nowDate()), period: 'custom', from, to }
      : makeFilters(nowDate())
  })
  const [sets, fill] = useState<string[]>([])
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [rev, update] = useState(0)
  const [showInbox, notify] = useState(false)
  const [plan, load] = useState<Plan>()
  const [pair, pairing] = useState(false)
  const [person, manage] = useState<Profile | null>()
  const [word, setWord] = useState<Pair>()
  const [metric, view] = useState<Metric>('checked')
  const [activeMode, setMode] = useState<'active' | 'personal' | 'archive' | 'assigned'>('active')
  const [stamp, time] = useState('')
  const generation = useRef(0)
  const reading = useRef(false)
  // This cache is scoped to the mounted, signed-in application. Never persist
  // family reports in the learner's IndexedDB or in the service worker.
  const recent = useRef(new Map<string, { value: Dashboard; at: number; rev: number }>())
  const refresh = () => update((v) => v + 1)
  function navigate(t: Tab) {
    change(t)
    load(undefined)
    warn('')
    window.scrollTo(0, 0)
    if (location.hash) history.replaceState(null, '', location.pathname)
  }
  function importWords(p: Plan) {
    load(p)
    notify(false)
    window.scrollTo(0, 0)
  }
  function progress(id: number, m: Metric) {
    choose(id)
    view(m)
    setFilters(makeFilters(family?.today || nowDate()))
    navigate('progress')
  }
  useEffect(() => {
    const updateWhenVisible = () => {
      // An interval must not invalidate an outstanding cold start or its retry.
      if (document.visibilityState === 'visible' && !reading.current) refresh()
    }
    const timer = setInterval(updateWhenVisible, 30000)
    window.addEventListener('online', updateWhenVisible)
    document.addEventListener('visibilitychange', updateWhenVisible)
    return () => {
      clearInterval(timer)
      window.removeEventListener('online', updateWhenVisible)
      document.removeEventListener('visibilitychange', updateWhenVisible)
    }
  }, [])
  useEffect(() => {
    const run = ++generation.current
    const current = () => generation.current === run
    async function data() {
      reading.current = true
      wait(true)
      warn('')
      try {
        const f = tab === 'progress' ? filters : makeFilters(nowDate())
        if (f.period === 'custom' && (!f.from || !f.to || f.from > f.to)) {
          warn('Проверьте даты начала и конца')
          setReports([])
          return
        }
        const params = new URLSearchParams({
          view: plan ? 'edit' : tab,
          child_id: String(selected),
          period: f.period,
          ...(f.period === 'custom' ? { from: f.from, to: f.to } : {}),
          include_archived: tab === 'library' ? 'true' : 'false',
          source: f.source,
          type: f.type,
          set_name: f.set_name,
        })
        const key = params.toString()
        const cacheable = tab !== 'access' && !plan
        const snapshot = cacheable ? recent.current.get(key) : undefined
        const saved = snapshot?.value
        if (saved) {
          setReportView(tab)
          setReports(saved.reports)
          if (
            snapshot &&
            snapshot.rev === rev &&
            Date.now() - snapshot.at < 15000 &&
            saved.family.today === nowDate(saved.family.timezone)
          ) {
            setFamily(saved.family)
            time(
              new Date(snapshot.at).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }),
            )
            return
          }
        }
        // The library and today's progress often have exactly the same rows.
        // Reuse a different view only when the server confirms an exact match.
        const basis = saved || (cacheable ? [...recent.current.values()].at(-1)?.value : undefined)
        if (cacheable) params.set('compact', 'true')
        if (basis?.revision) params.set('known', basis.revision)
        const raw = await request<Dashboard | { unchanged: true }>('parent/dashboard?' + params)
        const result = 'unchanged' in raw ? basis : expand(raw)
        if (!result) throw Error('Обновите отчёт')
        const { family: info, reports: newReports, sets: newSets } = result
        if (!current()) return
        if (info.device_id !== session.device_id) {
          location.reload()
          return
        }
        if (cacheable && result.revision) {
          const history = recent.current
          history.delete(key)
          history.set(key, { value: result, at: Date.now(), rev })
          if (history.size > 6) history.delete(history.keys().next().value!)
        }
        setZone(info.timezone)
        setFamily(info)
        if (selected && !info.profiles.some((p) => p.id === selected)) {
          choose(0)
          return
        }
        setReportView(plan ? undefined : tab)
        setReports(newReports)
        fill((old) => [...new Set([...old, ...newSets])].sort())
        time(new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }))
      } catch (e) {
        if (current()) {
          if (selected && e instanceof Error && 'status' in e && e.status === 404) {
            choose(0)
            return
          }
          warn(message(e))
        }
      } finally {
        if (current()) {
          reading.current = false
          wait(false)
        }
      }
    }
    void data()
    return () => {
      reading.current = false
      generation.current++
    }
  }, [rev, filters, selected, tab, plan])
  if (!family)
    return (
      <div className="loading">
        <Brand />
        {error ? (
          <>
            <Status text={error} />
            <button className="primary" onClick={refresh}>
              Повторить
            </button>
            <UpdateButton />
          </>
        ) : (
          <Spinner />
        )}
      </div>
    )
  const profiles = family.profiles
  const profileById = (id: number) => profiles.find((p) => p.id === id)
  const visible = profiles.filter((c) => !selected || selected === c.id)
  const displayed = (reportView === tab ? reports : []).filter((r) =>
    visible.some((p) => p.id === r.child_id),
  )
  const open = (report: Report, word: ReportWord) => setWord({ report, word })
  const create = () => manage(null)
  const title = nav.find((v) => v.id === tab)?.title
  const addPlan = (mode: Plan['mode']) => importWords({ mode, child: selected || undefined })
  return (
    <div className="parent-app">
      <aside className="side">
        <Brand />
        <nav>
          {nav.map(({ id, title, icon: Icon }) => (
            <button
              aria-current={tab === id && !plan ? 'page' : undefined}
              key={id}
              onClick={() => {
                view('checked')
                navigate(id)
              }}
            >
              <Icon />
              {title}
            </button>
          ))}
        </nav>
        <div className="side-foot">
          <span>Время семьи</span>
          <b>{family.timezone}</b>
        </div>
      </aside>
      <div className="parent-body">
        <header className="parent-top">
          <Brand />
          <div className="sync-time">{busy ? 'Обновляем…' : stamp ? 'Обновлено в ' + stamp : ''}</div>
          <div className="row">
            <button
              aria-label="Обновить"
              className="icon"
              disabled={busy}
              onClick={() => {
                refresh()
                void checkUpdate()
              }}
            >
              {busy ? <Spinner /> : <RefreshCw />}
            </button>
            <button
              aria-label="От детей"
              className="icon outline inbox-button"
              onClick={() => notify(true)}
            >
              <Bell />
              {!!family.inbox.length && <b>{family.inbox.length}</b>}
            </button>
          </div>
        </header>
        <main className="stack parent-main">
          {error && (
            <div className="stack tight">
              <Status text={error} />
              <button className="outline" onClick={refresh}>
                Повторить
              </button>
            </div>
          )}
          {plan ? (
            <Import plan={plan} profiles={profiles} close={() => load(undefined)} saved={refresh} />
          ) : tab === 'access' ? (
            family.access ? (
              <>
                <Access family={family} refresh={refresh} />
                <UpdateButton />
              </>
            ) : (
              <Spinner />
            )
          ) : (
            <>
              <div className="spread wrap page-heading">
                <h1>{title}</h1>
                {tab === 'home' && profiles.length > 0 && (
                  <button className="outline" onClick={create}>
                    <UserRoundPlus />
                    Новый профиль
                  </button>
                )}
              </div>
              {!profiles.length ? (
                <section className="panel welcome">
                  <Bird />
                  <div className="stack">
                    <div>
                      <h2>Создайте первый профиль</h2>
                      <p>
                        У каждого ребёнка будет свой словарь. Для входа на телефоне понадобится
                        одноразовый код.
                      </p>
                    </div>
                    <button className="primary large" onClick={create}>
                      <UserRoundPlus />
                      Создать профиль
                    </button>
                  </div>
                </section>
              ) : (
                <>
                  <div className="pills profiles">
                    <button aria-pressed={!selected} onClick={() => choose(0)}>
                      Все дети
                    </button>
                    {profiles.map((p) => (
                      <button key={p.id} aria-pressed={p.id === selected} onClick={() => choose(p.id)}>
                        {p.name}
                        {profiles.filter((k) => k.name === p.name).length > 1 ? ' · ' + p.id : ''}
                      </button>
                    ))}
                  </div>
                  {tab === 'home' && (
                    <>
                      <div className="quick-actions">
                        <button className="primary" onClick={() => addPlan('single')}>
                          <Plus />
                          Добавить слова
                        </button>
                        <button className="outline" onClick={() => addPlan('catalogue')}>
                          <BookCopy />
                          Назначить из словаря
                        </button>
                        <button className="outline" onClick={() => progress(selected, 'checked')}>
                          <ChartNoAxesColumn />
                          Прогресс
                        </button>
                      </div>
                      {!!family.inbox.length && (
                        <button className="notice-strip" onClick={() => notify(true)}>
                          <MailOpen />
                          <span>От детей · {family.inbox.length}</span>
                          <small>
                            {family.inbox.some((n) => n.kind === 'draft')
                              ? 'Нужен перевод'
                              : 'Проверить новые слова'}
                          </small>
                          <ChevronRight />
                        </button>
                      )}
                      <div className="spread wrap">
                        <h2>Сегодня</h2>
                        <small>
                          {new Date(family.today + 'T12:00:00Z').toLocaleDateString('ru-RU', {
                            weekday: 'long',
                            day: 'numeric',
                            month: 'long',
                            timeZone: 'UTC',
                          })}
                        </small>
                      </div>
                      <div className="people-grid">
                        {visible.map((c) => (
                          <ProfileCard
                            key={c.id}
                            child={c}
                            report={displayed.find((r) => r.child_id === c.id)}
                            settings={() => manage(c)}
                            connect={() => {
                              pairing(true)
                              manage(c)
                            }}
                            progress={(m) => progress(c.id, m)}
                            add={() => importWords({ mode: 'single', child: c.id })}
                          />
                        ))}
                      </div>
                    </>
                  )}
                  {tab === 'library' && (
                    <>
                      <div className="actions">
                        <button className="primary" onClick={() => addPlan('single')}>
                          <Plus />
                          Добавить слова
                        </button>
                        <button className="outline" onClick={() => addPlan('catalogue')}>
                          <LibraryBig />
                          Назначить из словаря
                        </button>
                        <button className="soft" onClick={() => addPlan('starter')}>
                          30 глаголов
                        </button>
                      </div>
                      <div className="pills">
                        {(['active', 'personal', 'assigned', 'archive'] as const).map((v, i) => (
                          <button key={v} aria-pressed={activeMode === v} onClick={() => setMode(v)}>
                            {['Активные', 'Добавили дети', 'Обязательные', 'Архив'][i]}
                          </button>
                        ))}
                      </div>
                      {displayed.map((r) => {
                        const items = r.words.filter((w) =>
                          activeMode === 'archive'
                            ? !w.active
                            : w.active &&
                              (activeMode === 'active' || w.required === (activeMode === 'assigned')),
                        )
                        return (
                          <section key={r.child_id} className="panel stack">
                            <div className="spread">
                              <h2>{r.name}</h2>
                              <span className="pill blue">{items.length}</span>
                            </div>
                            <WordList words={items} click={(w) => open(r, w)} />
                          </section>
                        )
                      })}
                    </>
                  )}
                  {tab === 'progress' && (
                    <Progress
                      reports={displayed}
                      profiles={profiles}
                      today={family.today}
                      filters={filters}
                      set={setFilters}
                      open={open}
                      sets={sets}
                      initial={metric}
                      saved={refresh}
                      focus={choose}
                    />
                  )}
                </>
              )}
            </>
          )}
        </main>
      </div>
      {person !== undefined && (
        <ProfileDialog
          family={family}
          initial={person}
          pair={pair}
          close={() => {
            manage(undefined)
            pairing(false)
          }}
          saved={(id) => {
            choose(id || 0)
            refresh()
          }}
        />
      )}
      {showInbox && (
        <Inbox
          family={family}
          close={() => notify(false)}
          refresh={refresh}
          complete={(n) => importWords({ mode: 'single', notice: n, child: n.child_id })}
        />
      )}
      {word && profileById(word.report.child_id) && (
        <WordModal
          word={word.word}
          child={profileById(word.report.child_id)!}
          from={word.report.from}
          to={word.report.to}
          close={() => setWord(undefined)}
          saved={refresh}
          assign={() => {
            setWord(undefined)
            importWords(
              word.word.required
                ? { mode: 'catalogue', entry: word.word.entry_id }
                : { mode: 'single', child: word.report.child_id, seed: word.word },
            )
          }}
        />
      )}
    </div>
  )
}
