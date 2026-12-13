import { useState } from 'react'
import { Check, List, Plus, Target } from 'lucide-react'
import { blank, convert, EditList, Paste, WordFields } from '../word'
import { Dialog, Spinner, Status } from '../shared'
import { message } from '../api'
import type { Word } from '../types'
import type { Result } from './outbox'
export default function Add({
  close,
  save,
  day,
  initial,
}: {
  close: () => void
  day?: string
  save: (items: Word[], today?: string) => Promise<Result | undefined>
  initial?: Word[]
}) {
  const [today, focus] = useState(false)
  const [items, set] = useState<Word[]>(initial ?? [blank()])
  const [mode, change] = useState<'single' | 'list' | 'edit'>(initial ? 'edit' : 'single')
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [issue, conflict] = useState<number>()
  const [done, finish] = useState('')
  function update(value: Word[]) {
    set(value)
    warn('')
    conflict(undefined)
  }
  async function send(choice?: Word['conflict']) {
    setError('')
    const ready = items.map((item, i) => ({
      ...convert(item),
      conflict: i + 1 === issue && choice ? choice : (item.conflict ?? 'ask'),
    }))
    for (const [i, w] of ready.entries()) {
      if (
        !w.en.trim() ||
        (w.type === 'irregular_verb' && ['v1', 'v2', 'v3'].some((f) => !w.forms?.[f]?.[0]?.trim()))
      ) {
        setError(
          (items.length > 1 ? 'Строка ' + (i + 1) + '. ' : '') +
            (w.type === 'word' ? 'Введи английское слово' : 'Заполни все три формы'),
        )
        return
      }
    }
    if (!items.length) return
    wait(true)
    try {
      const result = await save(ready, today ? day : undefined)
      const r = result?.personal
      if (result?.error) {
        setError(result.error)
        return
      }
      if (!r) {
        finish('Сохранено на телефоне. Отправим, когда появится связь.')
        return
      }
      if (r.errors.length) {
        const issue = r.errors[0]
        set(ready)
        conflict(issue.conflict ? issue.line : undefined)
        setError((items.length > 1 ? 'Строка ' + issue.line + '. ' : '') + issue.reason)
        return
      }
      if (r.accepted) {
        finish('Готово! После вопроса посмотри раздел «Мои слова».')
        return
      }
      finish(
        [
          r.added ? 'В словаре теперь на ' + r.added + ' больше.' : '',
          r.marked ? 'Отмечено на сегодня. Нажми «Учить сегодня» на главной.' : '',
          r.drafts ? 'Нужен перевод для ' + r.drafts + '. Родитель увидит запрос.' : '',
          r.review ? 'Родитель проверит перевод.' : '',
          r.existing ? 'Уже в словаре — ' + r.existing + '.' : '',
        ]
          .filter(Boolean)
          .join(' ') || 'Готово!',
      )
    } catch (e) {
      setError(message(e))
    } finally {
      wait(false)
    }
  }
  function setError(s: string) {
    warn(s)
  }
  return (
    <Dialog
      title={done ? 'Готово!' : 'Добавить слово'}
      close={() => {
        if (!busy) close()
      }}
    >
      {done ? (
        <div className="stack">
          <Status text={done} good />
          <button className="primary" onClick={close}>
            <Check />
            Понятно
          </button>
        </div>
      ) : (
        <div className="stack">
          {mode === 'single' && <WordFields personal word={items[0]} change={(w) => update([w])} />}
          {mode === 'list' && (
            <Paste
              personal
              onParse={(v) => {
                update(v)
                change('edit')
              }}
            />
          )}
          {mode === 'edit' && <EditList personal items={items} update={update} />}
          {day && mode !== 'list' && (
            <button
              type="button"
              className="mark-today"
              disabled={busy}
              aria-pressed={today}
              onClick={() => focus(!today)}
            >
              {today ? <Check /> : <Target />} Мне надо сегодня это выучить
            </button>
          )}
          <Status text={error} />
          {issue ? (
            <>
              <button className="primary" disabled={busy} onClick={() => send('separate')}>
                Это другое значение
              </button>
              <button className="soft" disabled={busy} onClick={() => send('review')}>
                Отправить на проверку
              </button>
            </>
          ) : (
            mode !== 'list' && (
              <button disabled={busy || !items.length} className="primary large" onClick={() => send()}>
                {busy ? (
                  <Spinner />
                ) : (
                  <>
                    <Plus />
                    Сохранить
                  </>
                )}
              </button>
            )
          )}
          {mode === 'single' ? (
            <button
              className="subtle"
              onClick={() => {
                change('list')
                warn('')
              }}
            >
              <List />
              Вставить список
            </button>
          ) : (
            <button
              className="subtle"
              onClick={() => {
                change('single')
                update([blank()])
              }}
            >
              Одно слово
            </button>
          )}
        </div>
      )}
    </Dialog>
  )
}
