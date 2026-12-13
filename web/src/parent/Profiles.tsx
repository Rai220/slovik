import { useEffect, useState } from 'react'
import {
  Archive,
  Check,
  KeyRound,
  LogOut,
  Plus,
  ShieldCheck,
  Smartphone,
  UserRoundPlus,
} from 'lucide-react'
import { dateTime, logout, message, post, request, uid } from '../api'
import type { Notice, Profile } from '../types'
import Invitations from './Invitations'
import { Copy, Dialog, InfoInstall, Spinner, Status } from '../shared'

export type Family = {
  can_invite?: boolean
  profiles: Profile[]
  timezone: string
  device_id: number
  defaults: Omit<Profile, 'id' | 'name'>
  inbox: Notice[]
  today: string
}
export function Avatar({ person }: { person: Pick<Profile, 'name' | 'id'> }) {
  return (
    <span aria-hidden="true" className={'avatar color' + (person.id % 5)}>
      {person.name[0]?.toUpperCase()}
    </span>
  )
}
export function Recipients({
  profiles,
  selected,
  choose,
  disabled = false,
  caption = 'Кому добавить',
}: {
  caption?: string
  profiles: Profile[]
  selected: number[]
  choose: (ids: number[]) => void
  disabled?: boolean
}) {
  return (
    <div className="recipients">
      <div className="spread">
        <b>{caption}</b>
        {profiles.length > 1 && !disabled && (
          <button
            type="button"
            aria-pressed={selected.length === profiles.length}
            className="subtle"
            onClick={() => choose(selected.length === profiles.length ? [] : profiles.map((p) => p.id))}
          >
            {selected.length === profiles.length ? 'Снять выбор' : 'Все дети'}
          </button>
        )}
      </div>
      <div className="actions">
        {profiles.map((c) => (
          <button
            key={c.id}
            type="button"
            disabled={disabled}
            className="choose-child"
            aria-pressed={selected.includes(c.id)}
            onClick={() =>
              choose(selected.includes(c.id) ? selected.filter((i) => i !== c.id) : [...selected, c.id])
            }
          >
            <Avatar person={c} />
            {c.name}
            {selected.includes(c.id) && <Check />}
          </button>
        ))}
      </div>
    </div>
  )
}
interface PairInfo {
  child_id: number
  code: string
  expires: null
}
export function ProfileDialog({
  family,
  initial,
  pair,
  close,
  saved,
}: {
  family: Family
  pair: boolean
  initial: Profile | null
  close: () => void
  saved: (id?: number) => void
}) {
  const [fields, update] = useState(initial ?? { ...family.defaults, id: 0, name: '' })
  const [code, setCode] = useState<PairInfo>()
  const [manageCode, setManageCode] = useState(pair)
  const [changed, setChanged] = useState(false)
  function finish() {
    if (busy) return
    if (changed) saved(fields.id)
    close()
  }
  async function cancelCode() {
    wait(true)
    warn('')
    try {
      await post('children/' + fields.id + '/code/revoke')
      saved(fields.id)
      close()
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  function showCode() {
    setManageCode(true)
    if (fields.has_code) void readCode(fields.id)
    else void issue(fields.id)
  }
  async function readCode(id: number) {
    wait(true)
    warn('')
    try {
      setCode(await request<PairInfo>('children/' + id + '/code'))
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [archive, confirm] = useState(false)
  const [operation] = useState(uid)
  const childLink = new URL('../child/', location.href).href
  async function issue(id: number) {
    setManageCode(true)
    setCode(undefined)
    wait(true)
    warn('')
    try {
      setCode(await post<PairInfo>('children/' + id + '/code'))
      setChanged(true)
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    if (pair && initial) {
      if (initial.has_code) void readCode(initial.id)
      else void issue(initial.id)
    }
  }, [pair, initial])
  async function save() {
    wait(true)
    warn('')
    try {
      const record = await post<Profile>(
        fields.id ? 'children/' + fields.id + '/settings' : 'children',
        {
          name: fields.name,
          daily: fields.daily,
          lesson_size: fields.lesson_size,
          reminder: fields.reminder,
          adult: !!fields.adult,
          activity_ids: fields.adult ? fields.activity_ids : [],
        },
        operation,
      )
      saved(record.id)
      if (!fields.id) {
        update(record)
        await issue(record.id)
      } else close()
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  async function disable() {
    wait(true)
    try {
      await post('children/' + fields.id + '/disable', { active: false })
      saved()
      close()
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <Dialog
      title={
        code
          ? 'Вход в тренажёр'
          : manageCode
            ? 'Код входа'
            : archive
              ? 'Приостановить доступ?'
              : fields.id
                ? 'Настройки профиля'
                : 'Новый профиль'
      }
      close={finish}
    >
      {code ? (
        <div className="stack">
          <p>
            Откройте тренажёр на телефоне и введите код для профиля <b>{fields.name}</b>.
          </p>
          <div className="pair">
            <strong>{code.code}</strong>
            <small>Без срока действия · Один вход</small>
            <Copy value={code.code} label="Скопировать код" />
          </div>
          <div className="stack tight">
            <b>Ссылка на тренажёр</b>
            <a className="break" href={childLink} rel="noreferrer" target="_blank">
              {childLink}
            </a>
            <Copy value={childLink} label="Скопировать ссылку" />
          </div>
          <Status text={error} />
          <div className="actions">
            <button className="primary grow" onClick={finish}>
              Готово
            </button>
            <button className="outline" disabled={busy} onClick={() => issue(fields.id)}>
              Заменить код
            </button>
          </div>
          <small>Новый код заменит этот. Уже подключённые устройства останутся в системе.</small>
          <button type="button" className="danger" disabled={busy} onClick={cancelCode}>
            Отозвать код
          </button>
        </div>
      ) : manageCode ? (
        <div className="stack">
          {busy ? (
            <Spinner />
          ) : fields.has_code ? (
            <>
              <p>Для профиля «{fields.name}» уже выдан бессрочный код. Он подходит для одного входа.</p>
              <p>Если код потерян, замените его. Старый сразу перестанет действовать.</p>
              <button className="primary" onClick={() => issue(fields.id)}>
                Заменить код
              </button>
              <button className="danger" onClick={cancelCode}>
                Отозвать код
              </button>
            </>
          ) : (
            <button className="primary" onClick={() => issue(fields.id)}>
              Получить код входа
            </button>
          )}
          <button className="outline" onClick={finish} disabled={busy}>
            Закрыть окно
          </button>
          <Status text={error} />
        </div>
      ) : archive ? (
        <div className="stack">
          <p>
            Сеансы и коды для профиля «{fields.name}» перестанут работать. Слова и история сохранятся.
            Восстановить профиль можно в разделе «Доступ».
          </p>
          <button className="danger" disabled={busy} onClick={disable}>
            Приостановить
          </button>
          <button className="soft" onClick={() => confirm(false)}>
            Отмена
          </button>
          <Status text={error} />
        </div>
      ) : (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <label>
            Имя или псевдоним
            <input
              autoComplete="off"
              required
              maxLength={50}
              placeholder="Как обращаться к ребёнку?"
              value={fields.name}
              onChange={(e) => update({ ...fields, name: e.target.value })}
            />
          </label>
          <div className="stack tight">
            <b>Как заниматься</b>
            <div className="segments">
              <button
                type="button"
                aria-pressed={!fields.adult}
                onClick={() => update({ ...fields, adult: false })}
              >
                Письменно
              </button>
              <button
                type="button"
                aria-pressed={!!fields.adult}
                onClick={() => update({ ...fields, adult: true })}
              >
                Взрослый режим
              </button>
            </div>
            <small>
              {fields.adult
                ? 'Карточки в обе стороны. Вы сами отмечаете, знаете ли перевод.'
                : 'Ребёнок пишет слово по памяти. Ответ проверяет Словик.'}{' '}
              {initial && !!initial.adult !== !!fields.adult
                ? 'При смене режима текущий вопрос закроется без оценки. История каждого режима сохранится.'
                : ''}
            </small>
          </div>
          <div className="grid2">
            <label>
              Новых слов в день
              <input
                min={0}
                max={100}
                type="number"
                inputMode="numeric"
                required
                defaultValue={fields.daily}
                onChange={(e) => update({ ...fields, daily: Number(e.target.value) })}
              />
            </label>
            <label>
              Вопросов за подход
              <input
                min={1}
                max={50}
                type="number"
                inputMode="numeric"
                required
                defaultValue={fields.lesson_size}
                onChange={(e) => update({ ...fields, lesson_size: Number(e.target.value) })}
              />
            </label>
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={!!fields.reminder}
              onChange={(e) =>
                update({ ...fields, reminder: e.target.checked ? family.defaults.reminder : '' })
              }
            />
            Ежедневное напоминание
          </label>
          {fields.reminder && (
            <label>
              Время · {family.timezone}
              <input
                type="time"
                required
                value={fields.reminder}
                onChange={(e) => update({ ...fields, reminder: e.target.value })}
              />
            </label>
          )}
          <small>
            Уведомления включаются на устройстве ребёнка. Они приходят, только если есть задания.
          </small>
          {fields.adult && family.profiles.some((c) => c.id !== fields.id) && (
            <div className="stack tight monitor-selection">
              <Recipients
                caption="Чьи занятия отслеживать"
                profiles={family.profiles.filter((c) => c.id !== fields.id)}
                selected={fields.activity_ids ?? []}
                choose={(activity_ids) => update({ ...fields, activity_ids })}
                disabled={busy}
              />
              <small>
                В этом профиле будут видны имена и время первого ответа выбранных учеников. Время
                уведомлений задаётся в настройках тренажёра.
              </small>
            </div>
          )}
          <Status text={error} />
          <button className="primary large" disabled={busy || !fields.name.trim()}>
            {busy ? (
              <Spinner />
            ) : fields.id ? (
              <>
                <Check />
                Сохранить
              </>
            ) : (
              <>
                <UserRoundPlus />
                Создать профиль
              </>
            )}
          </button>
          {fields.id > 0 && (
            <>
              <button type="button" className="soft" disabled={busy} onClick={showCode}>
                <KeyRound />
                {fields.has_code ? 'Управлять кодом входа' : 'Получить код входа'}
              </button>
              <button type="button" className="subtle" disabled={busy} onClick={() => confirm(true)}>
                <Archive />
                Приостановить доступ
              </button>
            </>
          )}
        </form>
      )}
    </Dialog>
  )
}
type Device = {
  family_push?: boolean
  id: number
  child_id: number | null
  label: string
  seen: string
  created: string
}
type Key = {
  id: number
  name: string
  read: boolean
  write: boolean
  child_ids: number[]
  created: string
}
function NewKey({ profiles, close }: { profiles: Profile[]; close: () => void }) {
  const [name, rename] = useState('Hermes')
  const [ids, choose] = useState<number[]>([])
  const [read, toggleRead] = useState(false)
  const [write, toggleWrite] = useState(false)
  const [token, setToken] = useState('')
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  async function create() {
    if (busy) return
    warn('')
    wait(true)
    try {
      setToken((await post<{ token: string }>('keys', { name, child_ids: ids, read, write })).token)
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <Dialog title="Ключ для Hermes" close={close}>
      {token ? (
        <div className="stack">
          <p>Сохраните секрет в TRAINER_API_TOKEN. После закрытия он не будет показан снова.</p>
          <code className="secret">{token}</code>
          <Copy value={token} />
          <button className="primary" onClick={close}>
            Готово
          </button>
        </div>
      ) : (
        <div className="stack">
          <label>
            Название
            <input maxLength={50} value={name} onChange={(e) => rename(e.target.value)} />
          </label>
          <Recipients caption="Доступные профили" profiles={profiles} selected={ids} choose={choose} />
          <label className="check">
            <input type="checkbox" checked={read} onChange={(e) => toggleRead(e.target.checked)} />
            Читать слова и отчёты
          </label>
          <label className="check">
            <input type="checkbox" checked={write} onChange={(e) => toggleWrite(e.target.checked)} />
            Добавлять и назначать слова
          </label>
          <Status text={error} />
          <button
            className="primary"
            disabled={busy || !name.trim() || !ids.length || !(read || write)}
            onClick={create}
          >
            Создать ключ
          </button>
        </div>
      )}
    </Dialog>
  )
}
export function Access({ family, refresh }: { family: Family; refresh: () => void }) {
  const [devices, update] = useState<{ devices: Device[]; disabled: { id: number; name: string }[] }>()
  const [keys, setKeys] = useState<Key[]>([])
  const [add, newKey] = useState(false)
  const [tested, setTested] = useState<number>()
  const [error, warn] = useState('')
  const [action, confirm] = useState<{ label: string; f: () => Promise<void> }>()
  const [busy, wait] = useState(false)
  function load() {
    Promise.all([
      request<{ devices: Device[]; disabled: { id: number; name: string }[] }>('devices'),
      request<Key[]>('keys'),
    ])
      .then(([d, k]) => {
        update(d)
        setKeys(k)
      })
      .catch((e) => warn(message(e)))
  }
  useEffect(load, [family])
  const lookup = (id: number) => family.profiles.find((p) => p.id === id)?.name || 'Приостановлен'
  async function change(url: string, body: object = {}) {
    await post(url, body)
    load()
    refresh()
  }
  async function run() {
    if (!action) return
    wait(true)
    warn('')
    try {
      await action.f()
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
      confirm(undefined)
    }
  }
  return (
    <div className="stack">
      <div>
        <h1>Доступ</h1>
        <p>Только подключённые вами устройства и ключи.</p>
      </div>
      <Status text={error} />
      <section className="panel stack">
        <h2 className="row">
          <Smartphone />
          Устройства
        </h2>
        {!devices && <Spinner />}
        {devices?.devices.map((d) => (
          <div key={d.id} className="spread wrap access-line">
            <div>
              <strong>
                {d.child_id ? lookup(d.child_id) : 'Родитель'} · {d.label}
              </strong>
              <p className="small">Активность · {dateTime(d.seen)}</p>
              {d.family_push && (
                <button
                  className="subtle"
                  onClick={() =>
                    confirm({
                      label: 'Отправить тестовый пуш на ' + d.label + ' · ' + lookup(d.child_id!) + '?',
                      f: async () => {
                        await post('devices/' + d.id + '/push-test')
                        setTested(d.id)
                      },
                    })
                  }
                >
                  Проверить семейный пуш
                </button>
              )}
              {tested === d.id && <Status good text="Сервис принял тестовый пуш" />}
            </div>
            {d.id === family.device_id ? (
              <span className="pill green">Это устройство</span>
            ) : (
              <button
                className="danger"
                onClick={() =>
                  confirm({
                    label: 'Отключить ' + d.label + '?',
                    f: () => change('devices/' + d.id + '/revoke'),
                  })
                }
              >
                Отключить
              </button>
            )}
          </div>
        ))}
        <InfoInstall />
      </section>
      {family.can_invite && <Invitations revision={family} />}
      <section className="panel stack">
        <div className="spread wrap">
          <h2 className="row">
            <ShieldCheck />
            Hermes
          </h2>
          <button className="soft" disabled={!family.profiles.length} onClick={() => newKey(true)}>
            <Plus />
            Новый ключ
          </button>
        </div>
        {!keys.length && (
          <p>
            Подключённых агентов нет. Каждому ключу можно разрешить доступ только к выбранным профилям.
          </p>
        )}
        {keys.map((k) => (
          <div className="spread wrap access-line" key={k.id}>
            <div>
              <b>{k.name}</b>
              <p className="small">
                {k.child_ids.map(lookup).join(', ')} ·{' '}
                {[k.read ? 'Чтение' : '', k.write ? 'Добавление' : ''].filter(Boolean).join(', ')}
              </p>
            </div>
            <button
              className="danger"
              onClick={() =>
                confirm({
                  label: 'Отозвать ключ «' + k.name + '»?',
                  f: () => change('keys/' + k.id + '/revoke'),
                })
              }
            >
              Отозвать
            </button>
          </div>
        ))}
        {add && (
          <NewKey
            profiles={family.profiles}
            close={() => {
              newKey(false)
              load()
            }}
          />
        )}
      </section>
      {!!devices?.disabled.length && (
        <section className="panel stack">
          <h2>Приостановленные профили</h2>
          {devices.disabled.map((d) => (
            <div key={d.id} className="spread wrap">
              <b>{d.name}</b>
              <button
                className="soft"
                onClick={() =>
                  confirm({
                    label: 'Восстановить профиль ' + d.name + '?',
                    f: () => change('children/' + d.id + '/disable', { active: true }),
                  })
                }
              >
                Восстановить
              </button>
            </div>
          ))}
        </section>
      )}
      <button
        className="danger"
        onClick={() => confirm({ label: 'Выйти из приложения родителя?', f: logout })}
      >
        <LogOut />
        Выйти из приложения
      </button>
      {action && (
        <Dialog title={action.label} close={() => confirm(undefined)}>
          <div className="grid2">
            <button className="soft" onClick={() => confirm(undefined)}>
              Отмена
            </button>
            <button className="primary" disabled={busy} onClick={run}>
              Подтвердить
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}
