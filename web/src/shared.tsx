import { useState, useEffect, useRef, type ReactNode, type FormEvent } from 'react'
import {
  ArrowRight,
  Bell,
  Check,
  ChevronDown,
  Copy as CopyIcon,
  Eye,
  EyeOff,
  Info,
  KeyRound,
  LoaderCircle,
  PlusSquare,
  Share,
  Smartphone,
  Volume2,
  X,
} from 'lucide-react'
import { database, deviceLabel, get, initWorker, message, post, put, role, type Login } from './api'
import mark from './mark.svg'
import bird from './bird.svg'
import './style.css'
export function Brand() {
  return (
    <div className="brand">
      <img src={mark} alt="" width="42" height="42" />
      <div>Словик{role === 'parent' && <small>Родитель</small>}</div>
    </div>
  )
}
export function Bird({ className = '' }: { className?: string }) {
  return <img className={'bird ' + className} draggable={false} src={bird} alt="" />
}
export function Spinner() {
  return <LoaderCircle className="spin" aria-label="Загрузка" />
}
export function Status({ text, good = false }: { text?: string; good?: boolean }) {
  return text ? (
    <div className={'status ' + (good ? 'good' : '')} role={good ? 'status' : 'alert'}>
      {good ? <Check /> : <Info />}
      <span>{text}</span>
    </div>
  ) : null
}
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <section className="empty">
      <Bird />
      <h3>{title}</h3>
      {children}
    </section>
  )
}
export function Copy({ value, label = 'Скопировать' }: { value: string; label?: string }) {
  const [done, setDone] = useState(false)
  const [error, setError] = useState(false)
  return (
    <>
      <button
        type="button"
        className="soft"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value)
            setDone(true)
            setTimeout(() => setDone(false), 1800)
          } catch {
            setError(true)
          }
        }}
      >
        {done ? <Check /> : <CopyIcon />}
        {done ? 'Скопировано' : label}
      </button>
      {error && <p>Выделите текст и скопируйте вручную.</p>}
    </>
  )
}
export function AudioButton({ text }: { text: string }) {
  const [warning, set] = useState('')
  function play() {
    set('')
    try {
      const t = new SpeechSynthesisUtterance(text)
      const voice = speechSynthesis.getVoices().find((v) => v.lang.startsWith('en'))
      if (voice) t.voice = voice
      t.lang = voice?.lang ?? 'en-US'
      t.rate = 0.87
      t.onerror = (e) => {
        if (!['interrupted', 'canceled'].includes(e.error)) set('Английский голос недоступен')
      }
      speechSynthesis.cancel()
      speechSynthesis.speak(t)
    } catch {
      set('Озвучка недоступна')
    }
  }
  return (
    <span className="speak">
      <button type="button" className="icon soft" onClick={play} aria-label={'Послушать ' + text}>
        <Volume2 />
      </button>
      {warning && <small role="status">{warning}</small>}
    </span>
  )
}
export function Dialog({
  title,
  close,
  children,
}: {
  title: string
  close: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <div className="dialog-box">
        <header>
          <h2>{title}</h2>
          <button type="button" className="icon" aria-label="Закрыть" onClick={close}>
            <X />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  )
}
export function Score({ value, label }: { value: number; label: string }) {
  return (
    <span className={'score s' + value}>
      <b>{value}/4</b> {label}
    </span>
  )
}
export function InfoInstall({ open = false }: { open?: boolean }) {
  return (
    <details className="install" open={open || undefined}>
      <summary>
        <Smartphone />
        Как добавить на экран «Домой»
        <ChevronDown />
      </summary>
      <div className="details-body">
        <p>
          <b>iPhone</b> · Откройте эту страницу в Safari. Нажмите <Share size={16} /> «Поделиться», затем{' '}
          <PlusSquare size={16} /> «На экран Домой». Если видите «Открывать как веб-приложение», включите
          этот пункт.
        </p>
        <p>
          <b>Android</b> · В меню Chrome выберите «Добавить на главный экран» или «Установить
          приложение».
        </p>
        {role === 'child' && (
          <p>
            <Bell size={16} /> Запустите приложение с иконки и введите код. Для напоминаний на iPhone
            нужна iOS 16.4 или новее. Можно заниматься и без них.
          </p>
        )}
      </div>
    </details>
  )
}
function SignIn({ onLogin }: { onLogin: (l: Login) => void }) {
  const child = role === 'child'
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [visible, setVisible] = useState(false)
  const onIOS = /iPhone|iPad|iPod/.test(navigator.userAgent)
  const standalone =
    matchMedia('(display-mode: standalone)').matches ||
    !!(navigator as Navigator & { standalone?: boolean }).standalone
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    if (code.replace(/[\s-]/g, '').length !== (child ? 8 : 24)) {
      setError(child ? 'В коде должно быть 8 символов' : 'В ключе должно быть 24 символа')
      return
    }
    setError('')
    setBusy(true)
    try {
      const session = await post<Login>('login', { role, code, device: deviceLabel() })
      await (await database).clear('state')
      await put('login', session)
      navigator.storage?.persist?.().catch(() => {})
      onLogin(session)
    } catch (e) {
      setError(message(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className={'signin ' + role}>
      <section className="auth-panel">
        <div className="art">
          <Brand />
          <Bird />
          <div className="art-text">{child ? 'Английский по словечку' : 'Английский в семье'}</div>
        </div>
        <div className="auth-content">
          <form onSubmit={submit} className="stack">
            <div>
              <h1>{child ? 'Привет!' : 'Вход для родителя'}</h1>
              <p>
                {child
                  ? 'Введи код от родителя, чтобы открыть свой словарь.'
                  : 'Введи родительский ключ, чтобы управлять профилями и смотреть прогресс.'}
              </p>
            </div>
            {child && onIOS && !standalone && (
              <div className="tip">
                <Share />
                <span>
                  Хочешь напоминания? Сначала добавь Словик на экран «Домой», затем введи код с иконки.
                </span>
              </div>
            )}
            <label>
              {child ? 'Код входа' : 'Родительский ключ'}
              <span className="auth-field">
                <KeyRound />
                <input
                  className={child ? 'code' : ''}
                  value={code}
                  placeholder={child ? 'XXXX-XXXX' : 'Введите ключ'}
                  lang="en"
                  enterKeyHint="go"
                  autoCapitalize="characters"
                  autoComplete={child ? 'one-time-code' : 'current-password'}
                  autoCorrect="off"
                  spellCheck="false"
                  maxLength={child ? 12 : 50}
                  type={child || visible ? 'text' : 'password'}
                  onChange={(e) => {
                    const s = e.currentTarget.value.toUpperCase()
                    setCode(
                      child
                        ? s
                            .replace(/[^A-Z0-9]/g, '')
                            .slice(0, 8)
                            .replace(/^(.{4})(.+)/, '$1-$2')
                        : s,
                    )
                    setError('')
                  }}
                />
                {!child && (
                  <button
                    aria-label={visible ? 'Скрыть' : 'Показать'}
                    onClick={() => setVisible(!visible)}
                    type="button"
                    className="icon"
                  >
                    {visible ? <EyeOff /> : <Eye />}
                  </button>
                )}
              </span>
            </label>
            <Status text={error} />
            <button className="primary large" disabled={busy}>
              {busy ? (
                <>
                  <Spinner />
                  Подключаемся…
                </>
              ) : (
                <>
                  Войти <ArrowRight />
                </>
              )}
            </button>
            {child && <small className="center">Код действует 10 минут и нужен один раз</small>}
          </form>
          {!standalone && <InfoInstall />}
        </div>
      </section>
    </main>
  )
}
export function Gate({ children }: { children: (l: Login) => ReactNode }) {
  const [session, set] = useState<Login | null>()
  const [error, warn] = useState(false)
  useEffect(() => {
    initWorker()
    get<Login>('login')
      .then((s) => set(s ?? null))
      .catch(() => warn(true))
    const recheck = async (e: PageTransitionEvent) => {
      if (e.persisted) location.reload()
    }
    window.addEventListener('pageshow', recheck)
    return () => window.removeEventListener('pageshow', recheck)
  }, [])
  if (error)
    return (
      <div className="loading">Разрешите хранение данных в браузере и откройте приложение заново.</div>
    )
  if (session === undefined)
    return (
      <div className="loading">
        <Brand />
        <Spinner />
      </div>
    )
  return session ? children(session) : <SignIn onLogin={set} />
}
