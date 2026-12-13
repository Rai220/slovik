import { useState } from 'react'
import { BellRing, Check, CheckCircle2, ChevronRight, Clock3, UsersRound } from 'lucide-react'
import { dateTime, message, post } from '../api'
import { Spinner, Status } from '../shared'

export interface Activity {
  day: string
  first_answer: boolean
  missing_at: string
  default_time: string
  people: { name: string; first_at: string | null }[]
}

function People({ activity }: { activity: Activity }) {
  return (
    <span className="activity-people">
      {activity.people.map((person, i) => (
        <span className="activity-person" key={i}>
          <span className="row">
            {person.first_at ? (
              <CheckCircle2 className="activity-ok" />
            ) : (
              <Clock3 className="activity-wait" />
            )}
            <strong>{person.name}</strong>
          </span>
          <span className={'pill ' + (person.first_at ? 'green' : 'yellow')}>
            {person.first_at ? 'Первый ответ в ' + dateTime(person.first_at, false) : 'Пока нет ответов'}
          </span>
        </span>
      ))}
    </span>
  )
}

export function FamilySummary({ activity, open }: { activity: Activity; open: () => void }) {
  return (
    <button
      type="button"
      className="panel family-summary"
      onClick={open}
      aria-label="Занятия семьи сегодня. Настроить уведомления"
    >
      <span className="spread">
        <span className="row">
          <UsersRound />
          Занятия семьи сегодня
        </span>
        <ChevronRight />
      </span>
      <People activity={activity} />
    </button>
  )
}

export function FamilySettings({
  activity,
  update,
  timezone,
  offline,
}: {
  activity: Activity
  update: (s: Activity) => void
  timezone: string
  offline: boolean
}) {
  const [first, setFirst] = useState(activity.first_answer)
  const [missing, setMissing] = useState(Boolean(activity.missing_at))
  const [hour, setHour] = useState(activity.missing_at || activity.default_time)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [saved, confirm] = useState(false)
  const changed = first !== activity.first_answer || (missing ? hour : '') !== activity.missing_at
  async function save() {
    if (pending || offline || !changed) return
    setPending(true)
    setError('')
    try {
      const next = await post<Activity>('push/activity', {
        first_answer: first,
        missing_at: missing ? hour : '',
      })
      confirm(true)
      update(next)
    } catch (e) {
      setError(message(e))
    } finally {
      setPending(false)
    }
  }
  return (
    <section className="panel stack activity-preferences">
      <h2 className="row">
        <UsersRound />
        Занятия семьи
      </h2>
      <People activity={activity} />
      <div className="activity-rules">
        <label className="check">
          <input
            type="checkbox"
            checked={first}
            disabled={offline || pending}
            onChange={(e) => {
              setFirst(e.target.checked)
              confirm(false)
            }}
          />
          <span>
            Когда позанимались<small>После первого ответа каждого за день</small>
          </span>
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={missing}
            disabled={offline || pending}
            onChange={(e) => {
              setMissing(e.target.checked)
              confirm(false)
            }}
          />
          <span>
            Если ещё не занимались<small>Одно уведомление, если у кого-то нет ответов</small>
          </span>
        </label>
      </div>
      {missing && (
        <label>
          Время проверки · {timezone}
          <input
            type="time"
            required
            value={hour}
            disabled={offline || pending}
            onChange={(e) => {
              setHour(e.target.value)
              confirm(false)
            }}
          />
        </label>
      )}
      <small>На экране блокировки имён нет. Ответы без сети появятся после синхронизации.</small>
      {error && <Status text={error} />}
      {changed ? (
        <button className="primary" disabled={offline || pending || (missing && !hour)} onClick={save}>
          {pending ? <Spinner /> : <Check />}Сохранить уведомления
        </button>
      ) : saved ? (
        <Status good text="Уведомления сохранены" />
      ) : null}
    </section>
  )
}

export function TestPush({ expired }: { expired: () => void }) {
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [sent, done] = useState(false)
  async function send() {
    wait(true)
    warn('')
    done(false)
    try {
      await post('push/test')
      done(true)
    } catch (e) {
      if (e instanceof Error && 'status' in e && e.status === 409) expired()
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <div className="stack tight">
      <button type="button" className="outline" disabled={busy} onClick={send}>
        {busy ? <Spinner /> : <BellRing />}Проверить доставку
      </button>
      {sent && (
        <Status good text="Сервис принял тестовый пуш. Проверьте уведомления на этом устройстве." />
      )}
      {error && <Status text={error} />}
    </div>
  )
}
