import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  BookOpen,
  ChevronRight,
  CloudCheck,
  CloudUpload,
  House,
  Plus,
  RefreshCw,
  RotateCw,
  Settings2,
  Sparkles,
  WifiOff,
} from 'lucide-react'
import {
  dateTime,
  Failure,
  message,
  nowDate,
  offline,
  post,
  request,
  setZone,
  wordsText,
  type Login,
} from '../api'
import { checkUpdate, UpdateButton } from '../updates'
import { Bird, Brand, Dialog, Empty, Spinner, Status } from '../shared'
import type { Home, Word } from '../types'
import { enqueue, pending, sync, type OfflineState, type Result } from './outbox'
import { display, move, offered, wordCount, type Lesson, type Receipt, type Packet } from './pack'
import ModeGuide from './ModeGuide'
import { NewChoices, TodayWords } from './TodayWords'
import { load, store, type Snapshot } from './lesson-store'
import Study, { FeedbackView } from './Study'
import Add from './Add'
import Library from './Library'
import Settings from './Settings'
import { FamilySummary, type Activity } from './FamilyActivity'
import './child.css'
type Tab = 'home' | 'words' | 'study' | 'settings'

function Today({
  home: h,
  activity,
  settings,
  start,
  plan,
  resumeToday,
  switchToGoals,
  add,
  words,
  busy,
}: {
  home: Home
  activity: Activity | null
  settings: () => void
  start: (plan?: Packet) => void
  plan?: Packet
  add: () => void
  words: (filter?: string) => void
  resumeToday: boolean
  switchToGoals: () => Promise<void>
  busy: boolean
}) {
  const extra = plan?.extra
  const review = plan?.alternative
  const unstarted = h.new + h.later
  return (
    <div className="stack today">
      <div>
        <h1>Привет, {h.name}!</h1>
        <ModeGuide adult={!!h.adult} />
      </div>
      <TodayWords
        goals={h.today_goals}
        plan={plan}
        start={start}
        busy={busy}
        active={h.ongoing}
        resume={resumeToday}
        switchToGoals={switchToGoals}
        open={() => words('На сегодня')}
      />
      <section className="hero">
        <div className="hero-content">
          <span className="hero-label">
            {resumeToday ? 'ТРЕНИРОВКА' : extra ? 'СЕГОДНЯ' : 'ПЛАН НА СЕГОДНЯ'}
          </span>
          <h2>
            {h.ongoing && !h.available
              ? 'Продолжим?'
              : h.available
                ? wordsText(h.available)
                : extra
                  ? h.used >= h.limit && h.limit > 0
                    ? 'План выполнен'
                    : 'Свободная тренировка'
                  : !h.total
                    ? 'Начнём?'
                    : h.limit === 0
                      ? 'Новые на паузе'
                      : 'План выполнен'}
          </h2>
          <div className="due-lines">
            {extra && plan ? (
              <>
                <span>
                  <Sparkles />
                  Начато <b>{h.used}</b>
                </span>
                <span>
                  <BookOpen />В словаре <b>{h.total}</b>
                </span>
              </>
            ) : (
              <>
                <span>
                  <RotateCw />
                  Повторить <b>{h.due}</b>
                </span>
                <span>
                  <Sparkles />
                  {h.limit > 0 && h.used >= h.limit ? (
                    <>
                      Начато <b>{h.used}</b>
                    </>
                  ) : (
                    <>
                      Новых <b>{h.new}</b>
                    </>
                  )}
                </span>
              </>
            )}
          </div>
          {h.available || h.ongoing || plan ? (
            <button className="sun large" onClick={() => start(plan)} disabled={busy}>
              {busy ? (
                <Spinner />
              ) : (
                <>
                  {h.ongoing
                    ? 'Продолжить'
                    : extra === 'new' && plan
                      ? 'Ещё ' + wordsText(wordCount(plan))
                      : extra === 'review'
                        ? 'Повторить слова'
                        : 'Начать'}
                  <ArrowRight />
                </>
              )}
            </button>
          ) : (
            <button className="sun large" onClick={add}>
              <Plus />
              Добавить
            </button>
          )}
        </div>
        <Bird />
      </section>
      {review && (
        <button className="soft large full" disabled={busy} onClick={() => start(review)}>
          <RotateCw /> Повторить знакомые
        </button>
      )}
      {unstarted > 0 && (
        <section className="panel stack tight vocabulary-links">
          <button type="button" className="goal-heading" onClick={() => words('Новые')}>
            <Sparkles />
            <b>Новые в словаре</b>
            <span>{unstarted}</span>
            <ChevronRight />
          </button>
          <small>
            {h.limit === 0
              ? 'Новые слова пока на паузе.'
              : h.ongoing
                ? 'К текущему подходу новые слова не добавляются. Выбери их после него.'
                : h.used >= h.limit
                  ? 'Дневная цель выполнена. Можно учить дальше.'
                  : 'Среди новых слов сначала идут твои.'}
          </small>
          <NewChoices plan={plan} start={start} busy={busy} />
        </section>
      )}
      {activity && <FamilySummary activity={activity} open={settings} />}
      {!h.available && !h.ongoing && h.next_due && (
        <div className="panel row next">
          <RotateCw size={20} />
          Следующий повтор · {dateTime(h.next_due)}
        </div>
      )}
      <div className="grid2 home-actions">
        <button className="panel" onClick={add}>
          <span className="square plus">
            <Plus />
          </span>
          <span>Добавить слово</span>
          <ChevronRight />
        </button>
        <button className="panel" onClick={() => words()}>
          <span className="square">
            <BookOpen />
          </span>
          <span>
            Мои слова <small>{h.total}</small>
          </span>
          <ChevronRight />
        </button>
      </div>
      <div className="panel stack tight mini-progress">
        <div className="spread">
          <h3>Мой прогресс</h3>
          <span className="pill green">
            {h.learned} из {h.total}
          </span>
        </div>
        <progress max={h.total || 1} value={h.learned} />
        <p>
          Выучено {wordsText(h.learned)} · Сегодня проверено {h.checked}
        </p>
        {h.drafts > 0 && (
          <button className="soft" onClick={() => words()}>
            Нужен перевод или проверка · {h.drafts}
          </button>
        )}
      </div>
    </div>
  )
}
export default function Child({ session }: { session: Login }) {
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const current = useRef<Snapshot | undefined>(undefined)
  const state = snapshot?.state
  const lesson = snapshot?.lesson
  const step = state && lesson ? display(lesson, state.home) : null
  const [tab, go] = useState<Tab>(location.hash === '#activity' ? 'settings' : 'home')
  const page = useRef(tab)
  const [wordFilter, filterWords] = useState('Все')
  const [marking, setMarking] = useState<number>()
  const markLock = useRef(false)
  const [activity, setActivity] = useState<Activity | null>(null)
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [disconnected, lost] = useState(!navigator.onLine)
  const [queued, count] = useState(0)
  const [add, show] = useState(false)
  const [retryItems, restore] = useState<Word[]>()
  const [notice, notify] = useState<Result[]>([])
  const [synching, spin] = useState(false)
  const [conflict, setConflict] = useState('')
  const [confirm, ask] = useState(false)
  const active = useRef(true)
  const saving = useRef(Promise.resolve())
  const inFlight = useRef<Promise<void> | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const retry = useRef(0)
  const pressing = useRef(false)

  function navigate(t: Tab) {
    page.current = t
    go(t)
    warn('')
    window.scrollTo(0, 0)
  }
  function displaySnapshot(value: Snapshot) {
    current.current = value
    setZone(value.state.timezone)
    setSnapshot(value)
  }
  // Only serialize the short local writes. A slow server never holds the UI lock.
  function change(fn: (old?: Snapshot) => Snapshot | undefined) {
    const next = saving.current.then(async () => {
      if (!active.current) return
      const old = current.current
      const value = fn(old)
      if (!value || value === old || session.child_id !== value.state.home.id) return
      await store(session, old, value)
      displaySnapshot(value)
    })
    saving.current = next.catch(() => {})
    return next
  }

  function openWords(filter = 'Все') {
    filterWords(filter)
    navigate('words')
    if (!inFlight.current && !markLock.current) void refresh()
  }
  async function download(
    mark?:
      | {
          assignment_id: number
          enabled: boolean
          day: string
          adult: boolean
          packet?: string
        }
      | { packet: string; count: number; phase: string; adult: boolean; day: string },
  ) {
    const before = current.current
    const { activity, pack, ...state } = await post<
      OfflineState & {
        activity?: Activity | null
        pack: Packet | null
      }
    >(
      mark ? ('count' in mark ? 'practice/today/start' : 'practice/today') : 'practice/pack',
      mark ?? { more: true },
    )
    if (!active.current) return
    // Family data is deliberately excluded from the offline database.
    setActivity(activity ?? null)
    await change((old) => {
      if (old !== before || old?.lesson?.dirty) return
      if (page.current === 'study' && old?.lesson?.phase !== 'done') return
      const lesson = pack
        ? {
            ...pack,
            dirty: false,
            device: session.device_id,
            since: old?.lesson?.packet === pack.packet ? old.lesson.since : Date.now(),
            receipt: old?.lesson?.packet === pack.packet ? old.lesson.receipt : undefined,
          }
        : undefined
      return { state, lesson }
    })
    if (
      navigator.setAppBadge &&
      typeof Notification !== 'undefined' &&
      Notification.permission === 'granted'
    ) {
      const n = state.home.available
      void (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => {})
    }
  }
  async function setGoal(id: number, enabled: boolean) {
    if (markLock.current) return
    markLock.current = true
    setMarking(id)
    try {
      if (inFlight.current) await inFlight.current
      if (current.current?.lesson?.dirty) await upload(current.current.lesson)
      const selected = current.current
      if (!selected || selected.lesson?.dirty) throw Error('Сначала дождись отправки ответов.')
      await download({
        assignment_id: id,
        enabled,
        day: nowDate(selected.state.timezone),
        adult: !!selected.state.home.adult,
        packet: selected.lesson?.packet,
      })
      lost(false)
    } finally {
      markLock.current = false
      setMarking(undefined)
    }
  }
  async function switchToGoals() {
    if (markLock.current) return
    if (!navigator.onLine) throw Error('Для смены подхода нужно подключение.')
    markLock.current = true
    setMarking(-1)
    try {
      if (inFlight.current) await inFlight.current
      if (current.current?.lesson?.dirty) await upload(current.current.lesson)
      const selected = current.current
      const old = selected?.lesson
      if (!old || old.dirty || !selected) throw Error('Сначала дождись отправки ответов.')
      if (old.phase !== 'ready' && old.phase !== 'done') {
        await download({
          packet: old.packet,
          count: old.events.length,
          phase: old.phase,
          day: nowDate(selected.state.timezone),
          adult: !!selected.state.home.adult,
        })
      }
      const goal = offered(current.current?.lesson)?.options?.today
      if (!goal) throw Error('Обнови словарь и проверь свой список на сегодня.')
      await start(goal)
    } finally {
      markLock.current = false
      setMarking(undefined)
    }
  }
  async function upload(p: Lesson) {
    const { packet, lesson_id, phase, events } = p
    const receipt = await post<Receipt>('practice/sync', {
      packet,
      lesson_id,
      phase,
      events,
      more: true,
    })
    if (receipt.packet !== packet || receipt.phase !== phase || receipt.accepted !== events.length)
      throw new Failure(0, 'Сервер не подтвердил ответы')
    await change((old) => {
      const latest = old?.lesson
      if (!old || latest?.packet !== packet) return
      // More taps may have been recorded since this request began.
      const dirty = latest.events.length !== events.length || latest.phase !== phase
      const state = receipt.summary ? { ...old.state, home: receipt.summary.home } : old.state
      const further = receipt.next?.options?.today
      if (
        !dirty &&
        latest.phase === 'done' &&
        latest.extra === 'today' &&
        further &&
        page.current === 'study'
      ) {
        const followUp = move({ ...further, device: session.device_id, dirty: false }, 'start')
        return { state, lesson: followUp }
      }
      return { state, lesson: { ...latest, dirty, receipt } }
    })
    setConflict('')
  }
  async function updateQueue() {
    const n = (await pending()).length
    count(n)
    return n
  }
  function schedule(delay = 12000) {
    if (timer.current !== undefined && delay) return
    clearTimeout(timer.current)
    timer.current = setTimeout(() => {
      timer.current = undefined
      if (current.current?.lesson?.dirty) void refresh(false)
    }, delay)
  }
  async function exchange(reload: boolean) {
    if (!navigator.onLine) {
      lost(true)
      return
    }
    spin(true)
    try {
      await saving.current
      const p = current.current?.lesson
      if (p?.dirty) {
        try {
          await upload(p)
        } catch (e) {
          if (e instanceof Failure && [404, 409, 422].includes(e.status)) {
            setConflict(e.message)
            lost(false)
            return
          }
          throw e
        }
      }
      // Preserve old-version queued answers and independently added words.
      if (await updateQueue()) {
        const results = await sync()
        if (results.length) notify((old) => [...old, ...results])
        if (await updateQueue()) throw new Failure(0, 'Отложенная отправка')
        reload = true
      }
      if (reload && !current.current?.lesson?.dirty && page.current !== 'study') await download()
      else if (reload && !p?.dirty) await request('me')
      retry.current = 0
      lost(false)
      warn('')
    } catch (e) {
      if (offline(e)) {
        retry.current++
        if (!navigator.onLine || retry.current >= 2 || !current.current) lost(true)
        if (retry.current === 1 && navigator.onLine && active.current)
          setTimeout(() => {
            if (active.current && retry.current === 1) void refresh()
          }, 1800)
      } else warn(message(e))
    } finally {
      spin(false)
    }
  }
  function refresh(reload = true): Promise<void> {
    if (!active.current || markLock.current) return Promise.resolve()
    if (inFlight.current) {
      const existing = inFlight.current
      return existing.then(() => {
        if (
          active.current &&
          !inFlight.current &&
          (current.current?.lesson?.dirty || (reload && page.current !== 'study'))
        )
          return refresh(reload)
      })
    }
    const job = exchange(reload).finally(() => {
      inFlight.current = null
    })
    inFlight.current = job
    return job
  }
  useEffect(() => {
    active.current = true
    async function boot() {
      try {
        const saved = await load(session)
        if (saved) displaySnapshot(saved)
        await updateQueue()
        await refresh()
      } catch (e) {
        warn(message(e))
      }
    }
    void boot()
    function update() {
      if (document.visibilityState === 'visible') void refresh()
      else if (current.current?.lesson?.dirty) void refresh(false)
    }
    const unavailable = () => lost(true)
    window.addEventListener('online', update)
    window.addEventListener('offline', unavailable)
    document.addEventListener('visibilitychange', update)
    const onWorkerMessage = (event: MessageEvent) => {
      if (event.data?.type === 'slovik-release') return
      if (event.data?.type === 'show-family') navigate('settings')
      update()
    }
    if (location.hash === '#activity')
      history.replaceState(null, '', location.pathname + location.search)
    navigator.serviceWorker?.addEventListener('message', onWorkerMessage)
    const poll = setInterval(() => {
      if (
        current.current &&
        document.visibilityState === 'visible' &&
        page.current !== 'study' &&
        !inFlight.current
      )
        void refresh()
    }, 60000)
    return () => {
      active.current = false
      clearInterval(poll)
      clearTimeout(timer.current)
      window.removeEventListener('online', update)
      window.removeEventListener('offline', unavailable)
      document.removeEventListener('visibilitychange', update)
      navigator.serviceWorker?.removeEventListener('message', onWorkerMessage)
    }
  }, [])
  useEffect(() => {
    if (!disconnected) return
    const retryNow = () => {
      if (document.visibilityState === 'visible' && navigator.onLine && !inFlight.current) void refresh()
    }
    const interval = setInterval(retryNow, 18000)
    return () => clearInterval(interval)
  }, [disconnected])
  async function act(action: Parameters<typeof move>[1]) {
    if (pressing.current) return
    pressing.current = true
    try {
      await change((old) => {
        if (!old?.lesson) return
        const next = move(old.lesson, action)
        if (next === old.lesson) return
        return { ...old, lesson: next }
      })
      if (current.current?.lesson?.phase === 'done') schedule(0)
      else schedule()
      window.scrollTo(0, 0)
    } catch (e) {
      warn(message(e))
    } finally {
      pressing.current = false
    }
  }
  async function addWords(items: Word[], today?: string) {
    const key = await enqueue({ path: 'personal', body: { items, today }, label: 'Новые слова' })
    const results = await sync()
    const result = results.find((v) => v.op.key === key)
    const others = results.filter((v) => v !== result)
    if (others.length) notify((r) => [...r, ...others])
    await updateQueue()
    void refresh()
    return result
  }
  async function start(selection?: Packet) {
    if (busy || pressing.current) return
    if (selection?.extra === 'today' && selection.date !== nowDate(current.current?.state.timezone)) {
      await refresh()
      warn('Сменился день. Выбери слова на сегодня заново.')
      return
    }
    let p = current.current?.lesson
    if (!p || (p.phase === 'done' && !p.dirty && !p.receipt?.next)) {
      wait(true)
      navigate('home')
      await refresh()
      wait(false)
      p = current.current?.lesson
    }
    if (!p || (p.phase === 'done' && !p.dirty && !p.receipt?.next)) {
      warn('Для загрузки нового подхода нужен интернет.')
      return
    }
    if (!offered(p)) {
      navigate('study')
      return
    }
    pressing.current = true
    let started = false
    try {
      await change((old) => {
        const plan = offered(old?.lesson)
        if (!old || !plan) return
        const choice = !selection
          ? plan
          : [plan, plan.alternative, ...Object.values(plan.options ?? {})].find(
              (c) => c?.packet === selection.packet,
            )
        if (!choice || (selection && choice.packet !== selection.packet)) return
        const next: Lesson = {
          ...choice,
          alternative: undefined,
          options: undefined,
          device: session.device_id,
          dirty: false,
          since: Date.now(),
        }
        started = true
        return { ...old, lesson: move(next, 'start') }
      })
      if (!started) {
        warn('Задания обновились. Выбери подход ещё раз.')
        return
      }
      schedule()
      navigate('study')
    } catch (e) {
      warn(message(e))
    } finally {
      pressing.current = false
    }
  }
  function leave() {
    navigate('home')
    void refresh()
  }
  function hint() {
    if (step?.kind !== 'question') return
    navigate('study')
    void act({ question_id: step.question_id, action: 'hint' })
  }
  async function replaceStale() {
    ask(false)
    try {
      await change((old) => old && { state: old.state })
      setConflict('')
      navigate('home')
      await refresh()
    } catch (e) {
      warn(message(e))
    }
  }
  if (!state)
    return (
      <div className="loading">
        <Brand />
        {disconnected || error ? (
          <Empty title="Не удалось загрузить занятие">
            <p>{error || 'Для первого запуска нужен интернет.'}</p>
            <button className="primary" onClick={() => void refresh()}>
              Попробовать ещё раз
            </button>
            <UpdateButton />
          </Empty>
        ) : (
          <Spinner />
        )}
      </div>
    )
  const locked = step?.kind === 'question' || step?.kind === 'adult' || (!lesson && state.home.locked)
  const todayGoals =
    lesson?.extra === 'today' && (lesson.phase !== 'done' || lesson.dirty)
      ? { ...state.home.today_goals, ...lesson.streaks }
      : state.home.today_goals
  const home = {
    ...state.home,
    today_goals: todayGoals,
    ongoing: !!step && (step.kind !== 'summary' || !!lesson?.dirty),
  }
  const unsent = queued + (lesson?.dirty ? 1 : 0)
  const nav = [
    { id: 'home', text: 'Главная', icon: House },
    { id: 'words', text: 'Мои слова', icon: BookOpen },
    { id: 'settings', text: 'Настройки', icon: Settings2 },
  ] as const
  const info = notice[0]
  return (
    <div className="child-app">
      <header className="appbar">
        <Brand />
        <nav className="child-nav">
          {nav.map(({ id, text, icon: Icon }) => (
            <button
              key={id}
              aria-current={tab === id ? 'page' : undefined}
              disabled={busy || !!marking}
              onClick={() => {
                if (id === 'words') return openWords()
                navigate(id)
                if (id === 'home') void refresh()
              }}
            >
              <Icon />
              {text}
            </button>
          ))}
        </nav>
        <button
          className="icon"
          aria-label="Обновить"
          disabled={busy || synching}
          onClick={() => {
            void refresh()
            void checkUpdate()
          }}
        >
          {synching ? <Spinner /> : <RefreshCw />}
        </button>
      </header>
      <main className="child-main stack">
        {(disconnected || queued > 0) && (
          <div className="tip offline">
            {disconnected ? <WifiOff /> : <CloudUpload />}
            <span className="grow">
              {!disconnected
                ? 'Слова ждут отправки.'
                : (navigator.onLine ? 'Сервер пока не ответил. ' : 'Без интернета. ') +
                  (lesson && lesson.phase !== 'done'
                    ? 'Подход доступен на устройстве.'
                    : unsent
                      ? 'Отправим сохранённое позже.'
                      : 'Для нового подхода нужна сеть.')}
            </span>
            <button onClick={() => void refresh()} disabled={synching}>
              Повторить
            </button>
          </div>
        )}
        <Status text={error} />
        {conflict && (
          <div className="tip stack">
            <span>{conflict}</span>
            <button className="soft" onClick={() => ask(true)}>
              Обновить задания
            </button>
          </div>
        )}
        {confirm && (
          <Dialog title="Загрузить заново?" close={() => ask(false)}>
            <div className="stack">
              <p>
                Задания изменились. Подтверждённый прогресс сохранится. Ответы, которые сервер не принял,
                будут удалены с телефона.
              </p>
              <button className="danger" onClick={replaceStale}>
                Загрузить заново
              </button>
              <button className="soft" onClick={() => ask(false)}>
                Отмена
              </button>
            </div>
          </Dialog>
        )}
        {tab === 'home' && (
          <Today
            home={home}
            activity={disconnected ? null : activity}
            settings={() => {
              navigate('settings')
              void refresh()
            }}
            start={start}
            plan={offered(lesson)}
            add={() => show(true)}
            words={openWords}
            switchToGoals={switchToGoals}
            resumeToday={lesson?.extra === 'today' && home.ongoing}
            busy={busy || !!marking}
          />
        )}
        {tab === 'study' && step && (
          <Study
            step={step}
            choose={act}
            back={leave}
            submit={act}
            next={(id) => void act(id ? 'intro' : 'next')}
            plan={offered(lesson)}
            start={start}
            extra={lesson?.extra}
            streaks={lesson?.streaks}
            busy={busy}
          />
        )}
        {tab === 'words' && (
          <Library
            state={{ ...state, home }}
            start={start}
            plan={offered(lesson)}
            filter={wordFilter}
            choose={filterWords}
            marking={marking}
            setGoal={setGoal}
            switchToGoals={switchToGoals}
            resumeToday={lesson?.extra === 'today' && home.ongoing}
            add={() => show(true)}
            locked={locked}
            offline={disconnected}
            resume={() => void start()}
            hint={hint}
          />
        )}
        {tab === 'settings' && (
          <Settings
            activity={disconnected ? null : activity}
            setActivity={setActivity}
            state={state}
            offline={disconnected}
            pending={unsent}
            refresh={() => void refresh()}
          />
        )}
      </main>
      {add && (
        <Add
          save={addWords}
          day={home.limit ? nowDate(state.timezone) : undefined}
          close={() => {
            show(false)
            restore(undefined)
          }}
          initial={retryItems}
        />
      )}
      {info && !add && (
        <Dialog title="Синхронизация" close={() => notify((v) => v.slice(1))}>
          <div className="stack">
            {info.feedback && !state.home.locked ? (
              <FeedbackView step={info.feedback} />
            ) : info.error || info.personal?.errors.length ? (
              <Status text={info.error || info.personal?.errors[0].reason} />
            ) : (
              <div className="row">
                <CloudCheck />
                Сохранённые данные отправлены.
              </div>
            )}
            {info.op.path === 'personal' && !!(info.error || info.personal?.errors.length) && (
              <button
                className="soft"
                onClick={() => {
                  if (info.op.path === 'personal') restore(info.op.body.items)
                  notify((v) => v.slice(1))
                  show(true)
                }}
              >
                Исправить список
              </button>
            )}
            <button className="primary" onClick={() => notify((v) => v.slice(1))}>
              {notice.length > 1 ? 'Дальше' : 'Понятно'}
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}
