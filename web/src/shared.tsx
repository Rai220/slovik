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
import {
  bindSession,
  database,
  deviceLabel,
  get,
  message,
  post,
  put,
  uid,
  role,
  type Login,
} from './api'
import { UpdateButton } from './updates'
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
// Fragments are excluded from requests to the static host. Remove the invitation
// from browser history before showing anything, and never persist it in IndexedDB.
function takeInvitation() {
  if (role !== 'parent' || !location.hash.startsWith('#join=')) return ''
  const token = new URLSearchParams(location.hash.slice(1)).get('join') ?? ''
  history.replaceState(null, '', location.pathname + location.search)
  return token
}
let invitationOnOpen = takeInvitation()

function freshParentKey() {
  const alphabet = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'
  const limit = Math.floor(256 / alphabet.length) * alphabet.length
  let value = ''
  while (value.length < 24) {
    for (const b of crypto.getRandomValues(new Uint8Array(32))) {
      if (b < limit) value += alphabet[b % alphabet.length]
      if (value.length === 24) break
    }
  }
  return value.match(/.{4}/g)!.join('-')
}

async function remember(session: Login, onLogin: (s: Login) => void) {
  const db = await database
  const tx = db.transaction('state', 'readwrite')
  await tx.store.clear()
  await tx.store.put(session, 'login')
  await tx.done
  bindSession(session, true)
  navigator.storage?.persist?.().catch(() => {})
  onLogin(session)
}

function JoinFamily({
  invite,
  onLogin,
  back,
}: {
  invite: string
  onLogin: (s: Login) => void
  back: () => void
}) {
  const [secret, setSecret] = useState('')
  const [saved, mark] = useState(false)
  const [busy, wait] = useState(true)
  const [error, warn] = useState('')
  const [checked, setChecked] = useState(false)
  useEffect(() => {
    let mounted = true
    post('family-invites/check', { invite })
      .then(() => {
        if (mounted) {
          setSecret(freshParentKey())
          setChecked(true)
        }
      })
      .catch((e) => {
        if (mounted) warn(message(e))
      })
      .finally(() => {
        if (mounted) wait(false)
      })
    return () => {
      mounted = false
    }
  }, [invite])
  async function claim() {
    if (!saved || busy || !checked) return
    wait(true)
    warn('')
    try {
      if (await get<Login>('login'))
        throw Error(
          'В другой вкладке уже выполнен вход. Откройте приглашение в отдельном профиле браузера.',
        )
      const session = await post<Login>('family-invites/activate', {
        invite,
        key: secret,
        device: deviceLabel(),
      })
      await remember(session, onLogin)
    } catch (e) {
      warn(message(e) + ' Если активация уже завершилась, войдите с сохранённым ключом.')
    } finally {
      wait(false)
    }
  }
  return (
    <main className="signin parent">
      <section className="auth-panel setup-family">
        <div className="art">
          <Brand />
          <Bird />
          <div className="art-text">Своя семья в Словике</div>
        </div>
        <div className="auth-content stack">
          <h1>Ваша семья</h1>
          {busy && !checked && (
            <div className="row">
              <Spinner />
              Проверяем приглашение…
            </div>
          )}
          {checked && (
            <>
              <p>
                Вы будете управлять своей семьёй. У пригласившего нет доступа к вашим профилям, словам и
                отчётам через приложение.
              </p>
              <div className="new-parent-key stack tight">
                <b>Личный ключ родителя</b>
                <code className="personal-key">{secret}</code>
                <Copy value={secret} label="Скопировать ключ" />
              </div>
              <small>
                Сохраните ключ в менеджере паролей. После активации он больше не показывается. Детям вы
                дадите отдельные коды.
              </small>
              <label className="check">
                <input type="checkbox" checked={saved} onChange={(e) => mark(e.target.checked)} />
                Ключ сохранён
              </label>
              <button className="primary large" disabled={!saved || busy} onClick={claim}>
                {busy ? <Spinner /> : 'Активировать семью'}
              </button>
            </>
          )}
          <Status text={error} />
          <button type="button" className="subtle" onClick={back} disabled={busy}>
            Войти с личным ключом
          </button>
        </div>
      </section>
    </main>
  )
}

function SignIn({ onLogin, initialInvite }: { onLogin: (l: Login) => void; initialInvite: string }) {
  const [invite, setInvite] = useState(initialInvite)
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
    if (!child && /^FAM-/.test(code.trim())) {
      setInvite(code.trim())
      setCode('')
      setError('')
      return
    }
    if (code.replace(/[\s-]/g, '').length !== (child ? 8 : 24)) {
      setError(child ? 'В коде должно быть 8 символов' : 'В ключе должно быть 24 символа')
      return
    }
    setError('')
    setBusy(true)
    try {
      // Persist only the operation ID. A lost response must not burn a second
      // code, even if the user closes the app and enters the same one again.
      const previous = await get<{ key: string; at: number }>('login-attempt')
      const attempt =
        previous && Date.now() - previous.at < 3600000
          ? previous
          : { key: 'login-' + uid(), at: Date.now() }
      await put('login-attempt', attempt)
      const session = await post<Login>('login', { role, code, device: deviceLabel() }, attempt.key)
      await remember(session, onLogin)
    } catch (e) {
      setError(message(e))
    } finally {
      setBusy(false)
    }
  }
  if (invite) return <JoinFamily invite={invite} onLogin={onLogin} back={() => setInvite('')} />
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
                  : 'Введите личный ключ или код приглашения для новой семьи.'}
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
              {child ? 'Код входа' : 'Родительский ключ или приглашение'}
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
            {child && <small className="center">Код без срока действия · Для одного входа</small>}
          </form>
          {!standalone && <InfoInstall />}
          <UpdateButton />
        </div>
      </section>
    </main>
  )
}
export function Gate({ children }: { children: (l: Login) => ReactNode }) {
  const [session, set] = useState<Login | null>()
  const [invite, showInvite] = useState(invitationOnOpen)
  const [error, warn] = useState(false)
  useEffect(() => {
    invitationOnOpen = ''
    const receiveInvite = () => {
      const code = takeInvitation()
      if (code) showInvite(code)
    }
    window.addEventListener('hashchange', receiveInvite)
    get<Login>('login')
      .then((s) => {
        if (s) bindSession(s)
        set(s ?? null)
      })
      .catch(() => warn(true))
    const recheck = async (e: PageTransitionEvent) => {
      if (e.persisted) location.reload()
    }
    window.addEventListener('pageshow', recheck)
    return () => {
      window.removeEventListener('pageshow', recheck)
      window.removeEventListener('hashchange', receiveInvite)
    }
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
  if (invite && session)
    return (
      <main className="signin parent">
        <section className="panel stack join-warning">
          <Brand />
          <h2>На этом устройстве уже открыт другой вход</h2>
          <p>
            Приглашение не использовано. Новому родителю нужно открыть ссылку на своём устройстве или в
            другом профиле браузера.
          </p>
          <button className="primary" onClick={() => showInvite('')}>
            Вернуться к своей семье
          </button>
        </section>
      </main>
    )
  return session ? (
    children(session)
  ) : (
    <SignIn
      key={invite || 'login'}
      initialInvite={invite}
      onLogin={(s) => {
        showInvite('')
        set(s)
      }}
    />
  )
}
