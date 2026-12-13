import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  BookOpen,
  ChevronRight,
  CloudCheck,
  House,
  Plus,
  RefreshCw,
  RotateCw,
  Settings2,
  Sparkles,
  Star,
  WifiOff,
} from 'lucide-react'
import {
  dateTime,
  get,
  message,
  offline,
  post,
  put,
  request,
  setZone,
  wordsText,
  type Login,
} from '../api'
import { Bird, Brand, Dialog, Empty, Spinner, Status } from '../shared'
import type { Answer, Home, Prompt, Step, Word } from '../types'
import { enqueue, pending, sync, type OfflineState, type Result } from './outbox'
import Study, { FeedbackView, type Choice } from './Study'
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
  add,
  words,
  busy,
}: {
  home: Home
  activity: Activity | null
  settings: () => void
  start: () => void
  add: () => void
  words: () => void
  busy: boolean
}) {
  return (
    <div className="stack today">
      <div>
        <h1>Привет, {h.name}!</h1>
        <p>
          {h.adult
            ? 'Взрослый режим · Перевод в обе стороны'
            : h.available
              ? 'Давай немного позанимаемся.'
              : h.attempts
                ? 'На сегодня уже есть результат.'
                : 'Здесь твой личный словарь.'}
        </p>
      </div>
      <section className="hero">
        <div className="hero-content">
          <span className="hero-label">СЕГОДНЯ</span>
          <h2>{h.available ? wordsText(h.available) : h.total ? 'Можно отдохнуть' : 'Начнём?'}</h2>
          <div className="due-lines">
            <span>
              <RotateCw />
              Повторить <b>{h.due}</b>
            </span>
            <span>
              <Sparkles />
              Новых <b>{h.new}</b>
            </span>
          </div>
          {h.available || h.ongoing ? (
            <button className="sun large" onClick={start} disabled={busy}>
              {busy ? (
                <Spinner />
              ) : (
                <>
                  {h.ongoing ? 'Продолжить' : 'Начать'} <ArrowRight />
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
      {activity && <FamilySummary activity={activity} open={settings} />}
      {h.later > 0 && (
        <div className="tip">
          <Star />
          <span>
            {h.daily === 0 || h.limit === 0
              ? 'Новые слова пока на паузе.'
              : 'Дневной лимит — ' +
                wordsText(h.limit) +
                '. Ещё ' +
                wordsText(h.later) +
                ' можно начать завтра.'}
          </span>
        </div>
      )}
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
        <button className="panel" onClick={words}>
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
          <button className="soft" onClick={words}>
            Нужен перевод или проверка · {h.drafts}
          </button>
        )}
      </div>
    </div>
  )
}
export default function Child({ session }: { session: Login }) {
  const [state, setState] = useState<OfflineState>()
  const [tab, go] = useState<Tab>(location.hash === '#activity' ? 'settings' : 'home')
  const [activity, setActivity] = useState<Activity | null>(null)
  const [step, setStep] = useState<Step | null>(null)
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [disconnected, lost] = useState(!navigator.onLine)
  const [queued, count] = useState(0)
  const [add, show] = useState(false)
  const [retryItems, restore] = useState<Word[]>()
  const [notice, notify] = useState<Result[]>([])
  const [synching, spin] = useState(false)
  const lock = useRef(false)
  const refreshRequested = useRef(false)
  const current = useRef<OfflineState | undefined>(undefined)
  const progress = useRef<Step | null>(null)
  const active = useRef(true)
  function view(s: Step | null) {
    progress.current = s
    setStep(s)
  }
  function navigate(t: Tab) {
    go(t)
    warn('')
    window.scrollTo(0, 0)
  }
  async function save(value: OfflineState) {
    if (!active.current || session.child_id !== value.home.id) return
    setZone(value.timezone)
    current.current = value
    setState(value)
    await put('safe', value)
  }
  async function fetchState() {
    // Keep the narrow family view in memory only. Never add it to the learner's offline cache.
    const { activity: familyToday, ...value } = await request<
      OfflineState & { activity?: Activity | null }
    >('practice/state?with_activity=true')
    setActivity(familyToday ?? null)
    if (current.current && !!current.current.home.adult !== !!value.home.adult) {
      view(null)
      go('home')
    }
    const currentStep = progress.current
    if (currentStep?.kind === 'question' && currentStep.ticket && !value.question) {
      value.question = currentStep
      value.reserve = value.reserve.filter((q) => q.question_id !== currentStep.question_id)
    }
    await save(value)
    lost(false)
    if (
      navigator.setAppBadge &&
      typeof Notification !== 'undefined' &&
      Notification.permission === 'granted'
    ) {
      const n = value.home.available
      void (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => {})
    }
  }
  async function updateQueue() {
    const n = (await pending()).length
    count(n)
    if (n) lost(true)
    return n
  }
  async function refresh() {
    if (!active.current) return
    // A reconnect can arrive while the first offline render still owns the lock.
    // Coalesce refreshes, but never lose the last online event.
    if (lock.current) {
      refreshRequested.current = true
      return
    }
    lock.current = true
    spin(true)
    warn('')
    try {
      const results = await sync()
      if (results.length) {
        notify((old) => [...old, ...results])
        if (progress.current === null) go('home')
      }
      await updateQueue()
      if (!navigator.onLine) {
        lost(true)
        return
      }
      await fetchState()
      await updateQueue()
    } catch (e) {
      if (offline(e)) lost(true)
      else warn(message(e))
    } finally {
      spin(false)
      lock.current = false
      if (refreshRequested.current) {
        refreshRequested.current = false
        if (navigator.onLine && active.current) void refresh()
      }
    }
  }
  useEffect(() => {
    active.current = true
    async function boot() {
      try {
        const saved = await get<OfflineState>('safe')
        if (saved && saved.home.id === session.child_id) {
          setZone(saved.timezone)
          current.current = saved
          setState(saved)
          if (saved.question?.ticket) view(saved.question)
        }
        await updateQueue()
        await refresh()
      } catch (e) {
        warn(message(e))
      }
    }
    void boot()
    const update = () => {
      if (document.visibilityState === 'visible') void refresh()
    }
    const unavailable = () => lost(true)
    window.addEventListener('online', update)
    window.addEventListener('offline', unavailable)
    document.addEventListener('visibilitychange', update)
    const onWorkerMessage = (event: MessageEvent) => {
      if (event.data?.type === 'show-family') {
        navigate('settings')
        void refresh()
      } else update()
    }
    if (location.hash === '#activity')
      history.replaceState(null, '', location.pathname + location.search)
    navigator.serviceWorker?.addEventListener('message', onWorkerMessage)
    const timer = setInterval(() => {
      if (current.current?.home && document.visibilityState === 'visible' && !progress.current)
        void refresh()
    }, 60000)
    return () => {
      active.current = false
      clearInterval(timer)
      window.removeEventListener('online', update)
      window.removeEventListener('offline', unavailable)
      document.removeEventListener('visibilitychange', update)
      navigator.serviceWorker?.removeEventListener('message', onWorkerMessage)
    }
  }, [])
  useEffect(() => {
    if (!disconnected) return
    const retry = () => {
      if (document.visibilityState === 'visible' && navigator.onLine && !lock.current) void refresh()
    }
    // Some WebKit versions do not emit online after restoring an offline page.
    const initial = setTimeout(retry, 1800)
    const timer = setInterval(retry, 18000)
    return () => {
      clearTimeout(initial)
      clearInterval(timer)
    }
  }, [disconnected])
  async function useReserve() {
    const st = current.current
    if (!st) return
    if (st.home.adult) {
      view(null)
      warn('Для показа перевода нужна связь. Повтори, когда сервер станет доступен.')
      return
    }
    const pendingRows = await pending()
    const submitted = new Set(
      pendingRows.flatMap((o) => (o.path === 'practice/answer' ? [o.body.question_id] : [])),
    )
    const available = st.reserve.filter(
      (q) => !submitted.has(q.question_id) && new Date(q.opens_at!).getTime() <= Date.now(),
    )
    const done = submitted.size
    const q = st.question && !submitted.has(st.question.question_id) ? st.question : available[0]
    if (!q) {
      view(null)
      warn('Больше нет сохранённых заданий. Можно добавить слова или вернуться после подключения.')
      return
    }
    const prompt = {
      ...q,
      done: q.done ?? done,
      target: q.target ?? done + available.length,
      remaining_in_session: q.remaining_in_session ?? available.length,
    }
    await save({
      ...st,
      question: prompt,
      reserve: st.reserve.filter((r) => r.question_id !== q.question_id),
    })
    view(prompt)
  }
  async function advance(intro?: number) {
    if (busy) return
    navigate('study')
    if (!intro && current.current?.question?.ticket) {
      view(current.current.question)
      return
    }
    if (disconnected || !navigator.onLine) {
      await useReserve()
      return
    }
    wait(true)
    try {
      const s = await post<Step>('practice/next', intro ? { ack_intro: intro } : {})
      view(s)
      if (s.kind === 'question') {
        await save({
          ...current.current!,
          question: s,
          home: { ...current.current!.home, ongoing: true, locked: true },
        })
        request<Prompt[]>('practice/reserve')
          .then((rows) => {
            const now = current.current
            if (now?.question?.question_id === s.question_id) void save({ ...now, reserve: rows })
          })
          .catch(() => {})
      } else if (s.kind === 'summary') {
        await save({ ...current.current!, home: s.home, question: null })
        void refresh()
      }
    } catch (e) {
      if (offline(e)) {
        lost(true)
        await useReserve()
      } else warn(message(e))
    } finally {
      wait(false)
    }
  }
  async function chooseAdult(choice: Choice) {
    const old = progress.current
    if (!old || old.kind !== 'adult' || busy) return
    const revealing = choice === 'know' || choice === 'dont_know'
    wait(true)
    warn('')
    try {
      const s = await post<Step>('practice/adult/' + (revealing ? 'reveal' : 'confirm'), {
        question_id: old.question_id,
        ...(revealing ? { choice } : { mistake: choice === 'mistake' }),
      })
      view(s)
      lost(false)
      if (s.kind === 'summary') {
        await save({ ...current.current!, home: s.home, question: null })
        void refresh()
      }
      window.scrollTo(0, 0)
    } catch (e) {
      if (offline(e)) {
        lost(true)
        warn('Выбор можно повторить. Он не засчитается дважды.')
      } else {
        view(null)
        navigate('home')
        void refresh()
        warn(message(e))
      }
    } finally {
      wait(false)
    }
  }
  async function submit(payload: Answer) {
    if (busy) return
    wait(true)
    warn('')
    try {
      const label = progress.current?.kind === 'question' ? progress.current.prompt : 'Вопрос'
      const key = await enqueue({ path: 'practice/answer', body: payload, label })
      const st = current.current!
      await save({
        ...st,
        question: null,
        home: { ...st.home, locked: false, ongoing: true },
        reserve: st.reserve.filter((v) => v.question_id !== payload.question_id),
      })
      const results = await sync()
      const result = results.find((v) => v.op.key === key)
      const others = results.filter((v) => v !== result)
      if (others.length) notify((r) => [...r, ...others])
      await updateQueue()
      if (result?.feedback) {
        view(result.feedback)
        lost(false)
      } else if (result?.error) {
        navigate('home')
        view(null)
        void refresh()
        warn(result.error)
      } else {
        lost(true)
        view(null)
      }
      window.scrollTo(0, 0)
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  async function addWords(items: Word[]) {
    const key = await enqueue({ path: 'personal', body: { items }, label: 'Новые слова' })
    const results = await sync()
    const result = results.find((v) => v.op.key === key)
    const others = results.filter((v) => v !== result)
    if (others.length) notify((r) => [...r, ...others])
    if (!(await updateQueue())) void refresh()
    return result
  }
  function start() {
    if (step && step.kind !== 'summary') navigate('study')
    else void advance()
  }
  function leave() {
    if (step?.kind === 'summary') view(null)
    navigate('home')
    void refresh()
  }
  function hint() {
    if (!state?.question) return
    view(state.question)
    navigate('study')
    void submit({ question_id: state.question.question_id, action: 'hint' })
  }
  if (!state)
    return (
      <div className="loading">
        <Brand />
        {disconnected || error ? (
          <Empty title="Пока нет связи">
            <p>{error || 'Для первого запуска нужен интернет.'}</p>
            <button className="primary" onClick={refresh}>
              Попробовать ещё раз
            </button>
          </Empty>
        ) : (
          <Spinner />
        )}
      </div>
    )
  const locked = !!state.question || state.home.locked || !!queued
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
              disabled={busy}
              onClick={() => {
                navigate(id)
                if (id === 'home') void refresh()
              }}
            >
              <Icon />
              {text}
            </button>
          ))}
        </nav>
        <button className="icon" aria-label="Обновить" disabled={busy || synching} onClick={refresh}>
          {synching ? <Spinner /> : <RefreshCw />}
        </button>
      </header>
      <main className="child-main stack">
        {(disconnected || queued > 0) && (
          <div className="tip offline">
            <WifiOff />
            <span className="grow">
              Нет связи{queued ? ' · Ждут отправки ' + queued : '. Ответы сохраним здесь.'}
            </span>
            <button onClick={refresh} disabled={synching}>
              Повторить
            </button>
          </div>
        )}
        <Status text={error} />
        {tab === 'home' && (
          <Today
            home={state.home}
            activity={disconnected ? null : activity}
            settings={() => {
              navigate('settings')
              void refresh()
            }}
            start={start}
            add={() => show(true)}
            words={() => navigate('words')}
            busy={busy}
          />
        )}
        {tab === 'study' && (
          <Study
            step={step}
            choose={chooseAdult}
            back={leave}
            submit={submit}
            next={advance}
            busy={busy}
            isOffline={disconnected}
            tryAgain={refresh}
            more={useReserve}
          />
        )}
        {tab === 'words' && (
          <Library
            state={state}
            add={() => show(true)}
            locked={locked}
            offline={disconnected}
            resume={start}
            hint={hint}
          />
        )}
        {tab === 'settings' && (
          <Settings
            activity={disconnected ? null : activity}
            setActivity={setActivity}
            state={state}
            offline={disconnected}
            pending={queued}
            refresh={refresh}
          />
        )}
      </main>
      {add && (
        <Add
          save={addWords}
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
