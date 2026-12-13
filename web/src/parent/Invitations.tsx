import { useEffect, useState } from 'react'
import { UserRoundPlus, UsersRound, Link2 } from 'lucide-react'
import { dateTime, message, post, request } from '../api'
import { Copy, Dialog, Spinner, Status } from '../shared'

type Pending = { id: string; note: string; created: string }
type Grant = { code: string; link: string }

export default function Invitations({ revision }: { revision: object }) {
  const [list, setList] = useState<Pending[]>([])
  const [dialog, open] = useState(false)
  const [chosen, select] = useState<Pending>()
  const [note, rename] = useState('')
  const [grant, setGrant] = useState<Grant>()
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [refresh, update] = useState(0)
  useEffect(() => {
    let live = true
    request<Pending[]>('family-invites')
      .then((rows) => {
        if (live) setList(rows)
      })
      .catch((e) => {
        if (live) warn(message(e))
      })
    return () => {
      live = false
    }
  }, [revision, refresh])
  async function create() {
    if (busy) return
    wait(true)
    warn('')
    try {
      setGrant(await post<Grant>('family-invites', { note }))
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
      update((n) => n + 1)
    }
  }
  async function show(item: Pending) {
    if (busy) return
    wait(true)
    warn('')
    try {
      setGrant(await request<Grant>('family-invites/' + item.id + '/link'))
      open(true)
    } catch (e) {
      warn(message(e))
      update((n) => n + 1)
    } finally {
      wait(false)
    }
  }
  function close() {
    if (busy) return
    open(false)
    rename('')
    setGrant(undefined)
    select(undefined)
    warn('')
  }
  async function cancel() {
    if (!chosen || busy) return
    wait(true)
    warn('')
    try {
      await post('family-invites/' + chosen.id + '/cancel')
      select(undefined)
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
      update((n) => n + 1)
    }
  }
  return (
    <section className="panel stack invites">
      <h2 className="row">
        <UsersRound />
        Другие семьи
      </h2>
      <p>
        Пригласите другого родителя в отдельную семью. У него будут свои дети, словарь и отчёты. В
        приложении ваши семьи не видят данные друг друга.
      </p>
      <button
        className="soft"
        onClick={() => {
          open(true)
          warn('')
        }}
      >
        <UserRoundPlus />
        Пригласить другую семью
      </button>
      {list.length > 0 && (
        <div className="stack tight">
          <b>Ожидают активации</b>
          {list.map((item) => (
            <div className="spread wrap access-line" key={item.id}>
              <div>
                <strong>{item.note || 'Новая семья'}</strong>
                <p className="small">{dateTime(item.created)} · Без срока действия</p>
              </div>
              <div className="actions">
                <button type="button" className="soft" disabled={busy} onClick={() => show(item)}>
                  <Link2 />
                  Показать ссылку
                </button>
                <button type="button" className="outline" disabled={busy} onClick={() => select(item)}>
                  Отозвать приглашение
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
      {!dialog && !chosen && <Status text={error} />}
      {dialog && (
        <Dialog title={grant ? 'Приглашение готово' : 'Отдельная семья'} close={close}>
          <div className="stack">
            {grant ? (
              <>
                <p>
                  Отправьте ссылку лично новому родителю. Он создаст свой секретный ключ на своём
                  устройстве.
                </p>
                <code className="secret invitation-url">{grant.link}</code>
                <Copy value={grant.link} label="Скопировать приглашение" />
                <details>
                  <summary>Если ссылка не открывается</summary>
                  <div className="stack tight">
                    <p>Откройте приложение родителя и введите этот код в поле входа.</p>
                    <code className="secret invitation-code">{grant.code}</code>
                    <Copy value={grant.code} label="Скопировать код" />
                  </div>
                </details>
                <small>
                  Ссылка действует без ограничения по времени до первой активации или отзыва. До
                  активации её можно открыть снова в разделе «Доступ».
                </small>
                <button className="primary" onClick={close}>
                  Готово
                </button>
              </>
            ) : (
              <>
                <label>
                  Пометка для себя · по желанию
                  <input
                    value={note}
                    onChange={(e) => rename(e.target.value)}
                    placeholder="Например, для друга"
                    maxLength={70}
                  />
                </label>
                <p>
                  Ссылку сможет использовать один человек. После активации вы не сможете войти в его
                  семью или управлять ею.
                </p>
                <button className="primary" disabled={busy} onClick={create}>
                  {busy ? <Spinner /> : <Link2 />}Создать приглашение
                </button>
              </>
            )}
            <Status text={error} />
          </div>
        </Dialog>
      )}
      {chosen && (
        <Dialog title="Отозвать приглашение?" close={close}>
          <div className="stack">
            <p>Ссылка перестанет работать. На уже созданные семьи это не повлияет.</p>
            <div className="grid2">
              <button className="outline" onClick={close}>
                Отмена
              </button>
              <button className="danger" onClick={cancel} disabled={busy}>
                Отозвать
              </button>
            </div>
            <Status text={error} />
          </div>
        </Dialog>
      )}
    </section>
  )
}
