import { useEffect, useState } from 'react'
import { Bell, BellOff, LogOut, RefreshCw, WifiOff } from 'lucide-react'
import { deviceLabel, logout, message, post, request } from '../api'
import { Dialog, InfoInstall, Spinner, Status } from '../shared'
import { UpdateButton } from '../updates'
import { FamilySettings, TestPush, type Activity } from './FamilyActivity'
import type { OfflineState } from './outbox'

interface PushConfig {
  enabled: boolean
  key: string | null
  reminder: string
}
function keyBytes(key: string) {
  const padding = '='.repeat((4 - (key.length % 4)) % 4)
  return Uint8Array.from(atob(key.replace(/-/g, '+').replace(/_/g, '/') + padding), (c) =>
    c.charCodeAt(0),
  )
}
export default function Settings({
  activity,
  setActivity,
  state,
  pending,
  offline,
  refresh,
}: {
  activity: Activity | null
  setActivity: (s: Activity) => void
  state: OfflineState
  pending: number
  offline: boolean
  refresh: () => void
}) {
  const [config, set] = useState<PushConfig>()
  const [busy, wait] = useState(false)
  const [confirm, ask] = useState(false)
  const [error, warn] = useState('')
  const [denied, deny] = useState('Notification' in window && Notification.permission === 'denied')
  const webPush = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window
  const ios = ['iPhone', 'iPad'].includes(deviceLabel())
  const standalone =
    window.matchMedia('(display-mode: standalone)').matches ||
    !!(navigator as Navigator & { standalone?: boolean }).standalone
  const supported = webPush && (!ios || standalone) && import.meta.env.PROD
  useEffect(() => {
    if (offline) return
    request<PushConfig>('push')
      .then(async (c) => {
        if (c.enabled && supported) {
          const r = await navigator.serviceWorker.getRegistration()
          if (!(await r?.pushManager?.getSubscription())) c.enabled = false
        }
        set(c)
      })
      .catch((e) => warn(message(e)))
  }, [offline, supported])
  async function toggle() {
    if (!config?.key || busy) return
    warn('')
    wait(true)
    try {
      if (!config.enabled) {
        const permission = await Notification.requestPermission()
        if (permission !== 'granted') {
          deny(permission === 'denied')
          return
        }
      }
      const registration = await navigator.serviceWorker.getRegistration()
      if (!registration?.active) throw Error('Открой приложение заново, чтобы завершить настройку.')
      const existing = await registration.pushManager.getSubscription()
      if (config.enabled) {
        await post('push/disable')
        await existing?.unsubscribe()
        await navigator.clearAppBadge?.()
        set({ ...config, enabled: false })
      } else {
        const sub =
          existing ??
          (await registration.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: keyBytes(config.key),
          }))
        await post('push', { endpoint: sub.endpoint, keys: sub.toJSON().keys })
        set({ ...config, enabled: true })
      }
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <div className="stack">
      <h1>Настройки</h1>
      {activity && (
        <FamilySettings
          activity={activity}
          update={setActivity}
          timezone={state.timezone}
          offline={offline}
        />
      )}
      <section className="panel stack">
        <div className="row">
          <Bell />
          <h2>{activity ? 'Это устройство' : 'Напоминания'}</h2>
        </div>
        {state.home.reminder ? (
          <p>
            Личное напоминание в {state.home.reminder} по времени семьи, если есть задания. Время можно
            изменить в приложении родителя.
          </p>
        ) : (
          <p>Личное напоминание о занятии отключено.</p>
        )}
        {!supported ? (
          <p>
            {ios
              ? 'На iPhone с iOS 16.4 или новее открой Словик с экрана «Домой».'
              : 'В этом браузере уведомления недоступны. Занятия работают и без них.'}
          </p>
        ) : denied ? (
          <p>Уведомления запрещены. Их можно разрешить в настройках устройства.</p>
        ) : (
          <button
            className="soft"
            disabled={
              offline || busy || !config?.key || (!state.home.reminder && !activity && !config.enabled)
            }
            onClick={toggle}
          >
            {busy ? (
              <Spinner />
            ) : config?.enabled ? (
              <>
                <BellOff />
                {activity ? 'Отключить все уведомления' : 'Отключить напоминания'}
              </>
            ) : (
              <>
                <Bell />
                {activity ? 'Включить уведомления' : 'Включить напоминания'}
              </>
            )}
          </button>
        )}
        {supported && !denied && !offline && config?.enabled && (
          <TestPush
            expired={() => {
              set({ ...config, enabled: false })
              warn('Включите уведомления заново на этом устройстве.')
            }}
          />
        )}
        <Status text={error} />
        {!standalone && <InfoInstall />}
      </section>
      <section className="panel stack">
        <h2>{state.home.name}</h2>
        <p>
          {deviceLabel()} · {state.timezone}
        </p>
        <div className="row">
          {offline && <WifiOff />}
          <span>
            {offline
              ? 'Синхронизация отложена'
              : 'Последняя синхронизация · ' +
                new Date(state.home.server_time).toLocaleTimeString('ru-RU', {
                  hour: '2-digit',
                  minute: '2-digit',
                })}
            {pending > 0 ? ' · В очереди ' + pending : ''}
          </span>
        </div>
        <button className="soft" onClick={refresh}>
          <RefreshCw />
          Синхронизировать
        </button>
        <button className="danger" disabled={!!pending || offline} onClick={() => ask(true)}>
          <LogOut />
          Выйти из профиля
        </button>
        {(pending > 0 || offline) && (
          <small>Перед выходом нужно подключиться к сети и отправить ответы.</small>
        )}
      </section>
      <UpdateButton />
      {confirm && (
        <Dialog title="Выйти из профиля?" close={() => ask(false)}>
          <div className="stack">
            <p>На этом устройстве удалятся локальные данные. Для входа попроси у родителя новый код.</p>
            <button
              className="danger"
              onClick={() =>
                logout().catch((e) => {
                  ask(false)
                  warn(message(e))
                })
              }
            >
              Выйти
            </button>
            <button className="soft" onClick={() => ask(false)}>
              Отмена
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}
