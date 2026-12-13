import { useEffect, useMemo, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  BookCopy,
  Check,
  CheckCheck,
  FileText,
  Layers,
  Search,
  SquarePen,
} from 'lucide-react'
import { message, post, request, uid } from '../api'
import { blank, convert, EditList, Paste, WordFields } from '../word'
import type { Article, ImportResult, Notice, Profile, Word } from '../types'
import { Spinner, Status } from '../shared'
import { Recipients } from './Profiles'

export interface Plan {
  mode: 'single' | 'list' | 'starter' | 'catalogue'
  child?: number
  notice?: Notice
  seed?: Word
  entry?: number
}
type Mode = Plan['mode'] | 'edit'
export default function Import({
  plan,
  profiles,
  close,
  saved,
}: {
  plan: Plan
  profiles: Profile[]
  close: () => void
  saved: () => void
}) {
  const [mode, setMode] = useState<Mode>(plan.mode)
  const [ids, choose] = useState<number[]>(
    plan.child ? [plan.child] : profiles.length === 1 ? [profiles[0].id] : [],
  )
  const [entryIds, setEntries] = useState<number[]>(plan.entry ? [plan.entry] : [])
  const [rows, setRows] = useState<Word[]>(
    plan.notice
      ? [{ ...convert(plan.notice.data), draft_id: plan.notice.id }]
      : [plan.seed ? convert(plan.seed) : blank()],
  )
  const [catalogue, fill] = useState<Article[]>([])
  const [setName, rename] = useState('')
  const [search, query] = useState('')
  const [preview, setPreview] = useState<ImportResult>()
  const [done, finish] = useState<ImportResult>()
  const [error, warn] = useState('')
  const [busy, wait] = useState(false)
  const [key, rekey] = useState(uid)
  const [loading, spin] = useState(false)
  const names = profiles
    .filter((p) => ids.includes(p.id))
    .map((p) => p.name)
    .join(', ')
  const isCatalog = mode === 'catalogue'
  const count = isCatalog ? entryIds.length : rows.length
  const items = useMemo(() => rows.map(convert), [rows])
  const invalid = Object.fromEntries((preview?.errors ?? []).map((row) => [row.line, row.reason]))
  const labels = Object.fromEntries(
    (preview?.rows ?? []).map((r) => [
      r.line,
      r.new ? 'Новое' : r.promoted ? 'Станет обязательным' : r.assigned ? 'Из словаря' : 'Уже назначено',
    ]),
  )
  function reset() {
    setPreview(undefined)
    warn('')
    rekey(uid())
  }
  function edit(next: Word[]) {
    setRows(next)
    reset()
  }
  function switchMode(m: Mode) {
    reset()
    setMode(m)
    setRows([blank()])
    if (setName === 'Неправильные глаголы') rename('')
  }
  useEffect(() => {
    let alive = true
    if (mode === 'catalogue' || mode === 'starter') {
      spin(true)
      const load =
        mode === 'catalogue'
          ? request<Article[]>('catalogue').then((all) => {
              if (alive) fill(all)
            })
          : request<Word[]>('starter').then((data) => {
              if (alive) {
                setRows(data)
                rename('Неправильные глаголы')
              }
            })
      load
        .catch((e) => warn(message(e)))
        .finally(() => {
          if (alive) spin(false)
        })
    } else spin(false)
    return () => {
      alive = false
    }
  }, [mode])
  async function submit(write: boolean) {
    if (!ids.length || busy || !count) return
    wait(true)
    warn('')
    try {
      const payload = {
        child_ids: ids,
        set_name: setName,
        dry_run: !write,
        ...(isCatalog ? { entry_ids: entryIds } : { items }),
      }
      const result = await post<ImportResult>(
        isCatalog ? 'assignments' : 'words/batch',
        payload,
        write ? key : undefined,
      )
      if (write) {
        finish(result)
        saved()
        window.scrollTo(0, 0)
      } else {
        setPreview(result)
        setTimeout(
          () =>
            document.querySelector('#preview')?.scrollIntoView({ block: 'center', behavior: 'smooth' }),
          30,
        )
      }
    } catch (e) {
      warn(message(e))
    } finally {
      wait(false)
    }
  }
  const recipients = (r: ImportResult) => (
    <div className="stack tight">
      {r.children.map((line) => (
        <div className="import-row" key={line.child_id}>
          <b>{profiles.find((p) => p.id === line.child_id)?.name}</b>
          <p>
            Назначено {line.assigned} · Уже есть {line.already_assigned}
            {line.promoted > 0 ? ' · Переведено в обязательные ' + line.promoted : ''}
          </p>
        </div>
      ))}
    </div>
  )
  if (done)
    return (
      <div className="panel stack">
        <div className="row">
          <span className="square plus">
            <CheckCheck />
          </span>
          <h1>Слова сохранены</h1>
        </div>
        <p>
          Новых статей — {done.created_entries}. Отклонено строк — {done.rejected}.
        </p>
        {recipients(done)}
        <button className="primary" onClick={close}>
          Готово
        </button>
      </div>
    )
  return (
    <div className="stack import">
      <div className="row">
        <button className="icon outline" onClick={close} disabled={busy} aria-label="Назад">
          <ArrowLeft />
        </button>
        <h1>{plan.notice ? 'Дополнить слово' : isCatalog ? 'Назначить слова' : 'Добавить слова'}</h1>
      </div>
      <section className="panel stack">
        <Recipients
          profiles={profiles}
          selected={ids}
          choose={(v) => {
            choose(v)
            reset()
          }}
          disabled={!!plan.notice}
        />
        <label>
          Набор · по желанию
          <input
            placeholder="Например, урок 5"
            maxLength={100}
            value={setName}
            onChange={(e) => {
              rename(e.target.value)
              reset()
            }}
          />
        </label>
      </section>
      <section className="panel stack">
        {!plan.notice && (
          <div className="import-modes">
            {(
              [
                { id: 'single', label: 'Одно слово', icon: SquarePen },
                { id: 'list', label: 'Список или CSV', icon: FileText },
                { id: 'starter', label: '30 глаголов', icon: Layers },
                { id: 'catalogue', label: 'Из словаря', icon: BookCopy },
              ] as const
            ).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                aria-pressed={mode === id || (mode === 'edit' && id === 'list')}
                onClick={() => {
                  if (mode !== id) switchMode(id)
                }}
                disabled={busy}
              >
                <Icon />
                {label}
              </button>
            ))}
          </div>
        )}
        {loading ? (
          <Spinner />
        ) : isCatalog ? (
          <>
            <label className="search">
              <Search />
              <input
                type="search"
                value={search}
                placeholder="Слово или перевод"
                onChange={(e) => query(e.target.value)}
              />
            </label>
            {catalogue.length ? (
              <div className="catalogue-select">
                {catalogue
                  .filter((w) => (w.en + ' ' + w.ru).toLowerCase().includes(search.toLowerCase()))
                  .map((a) => (
                    <label key={a.id} className="check">
                      <input
                        type="checkbox"
                        checked={entryIds.includes(a.id)}
                        onChange={() => {
                          setEntries(
                            entryIds.includes(a.id)
                              ? entryIds.filter((i) => i !== a.id)
                              : [...entryIds, a.id],
                          )
                          reset()
                        }}
                      />
                      <span>
                        <b>{a.en}</b> · {a.ru}
                      </span>
                    </label>
                  ))}
              </div>
            ) : (
              <p>Общий словарь пока пуст. Добавьте первое слово или список.</p>
            )}
          </>
        ) : mode === 'single' ? (
          <>
            <WordFields word={rows[0]} change={(w) => edit([w])} />
            {invalid[1] && <Status text={'Строка 1. ' + invalid[1]} />}
          </>
        ) : mode === 'list' ? (
          <Paste
            onParse={(words) => {
              setMode('edit')
              edit(words)
            }}
          />
        ) : (
          <>
            <div className="spread wrap">
              <b>Строк в списке · {rows.length}</b>
              {mode === 'edit' && (
                <button className="soft" onClick={() => switchMode('list')}>
                  Вставить заново
                </button>
              )}
            </div>
            <EditList items={rows} errors={invalid} labels={labels} update={edit} />
          </>
        )}
      </section>
      {mode !== 'list' && !loading && (
        <section className="panel stack" id="preview">
          <div>
            <h3>Проверка перед сохранением</h3>
            <p>{ids.length ? 'Получатели — ' + names : 'Сначала выберите ребёнка'}</p>
            {setName && <small>Набор · {setName}</small>}
          </div>
          {!!preview && (
            <>
              <p>
                Новых статей — {preview.created_entries}. Строк с ошибками — {preview.rejected}.
              </p>
              {recipients(preview)}
              {preview.errors.length > 0 && (
                <div className="status">
                  <div>
                    {preview.errors.map((i) => (
                      <div key={i.line}>
                        Строка {i.line}. {i.reason}
                      </div>
                    ))}
                    <b>Исправьте строки или удалите их. Слова пока не сохранены.</b>
                  </div>
                </div>
              )}
            </>
          )}
          <Status text={error} />
          {preview && !preview.errors.length ? (
            <button className="primary large" disabled={busy} onClick={() => submit(true)}>
              {busy ? (
                <Spinner />
              ) : (
                <>
                  <Check />
                  Подтвердить · {count}
                </>
              )}
            </button>
          ) : (
            <button
              className="primary large"
              disabled={busy || !count || !ids.length}
              onClick={() => submit(false)}
            >
              {busy ? (
                <Spinner />
              ) : (
                <>
                  Предпросмотр <ArrowRight />
                </>
              )}
            </button>
          )}
        </section>
      )}
    </div>
  )
}
