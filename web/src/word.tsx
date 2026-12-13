import Papa from 'papaparse'
import { useState } from 'react'
import { BookOpen, ChevronDown, FileUp, PencilLine, Plus, Trash2 } from 'lucide-react'
import type { Word } from './types'
import { formNames } from './api'

export function blank(verb = false): Word {
  return {
    type: verb ? 'irregular_verb' : 'word',
    en: '',
    ru: '',
    ...(verb ? { forms: { v1: [], v2: [], v3: [] } } : {}),
  }
}
export function split(s: string) {
  return s.split(/\s*\/\s*/g)
}
export function convert(word: Word): Word {
  const verb = word.type === 'irregular_verb'
  const out: Word = {
    type: word.type,
    en: word.en,
    ru: word.ru,
    ...(verb ? { forms: word.forms } : { answers: word.answers ?? word.forms?.word?.slice(1) ?? [] }),
    ...(word.draft_id ? { draft_id: word.draft_id } : {}),
    prompts: Object.fromEntries(Object.entries(word.prompts || {}).filter(([, v]) => v.trim())),
    example: word.example || '',
    transcription: word.transcription || '',
    explanation: word.explanation || '',
    tags: word.tags || [],
  }
  if (!verb && word.infinitive && !/^to /i.test(word.en)) out.en = 'to ' + word.en
  return out
}
export function parseList(text: string, file = false): Word[] {
  const s = text.replace(/^\ufeff/, '').trim()
  if (!s) return []
  const first = s.split('\n')[0]
  const delimiter = first.includes('\t')
    ? '\t'
    : first.includes(';')
      ? ';'
      : file || (!/[–—]|\s-\s/.test(first) && first.includes(','))
        ? ','
        : '\u001f'
  const parsed = Papa.parse<string[]>(s, { delimiter, skipEmptyLines: 'greedy' })
  if (parsed.errors.length)
    throw Error(
      'Не удалось прочитать строку ' + ((parsed.errors[0].row ?? 0) + 1) + '. Проверьте кавычки.',
    )
  const rows = parsed.data
  if (
    /^(en|english|английский|слово|v1)$/i.test(rows[0]?.[0]?.trim() || '') &&
    /^(ru|russian|перевод|значение|v2)$/i.test(rows[0]?.[1]?.trim() || '')
  )
    rows.shift()
  return rows.map((row) => {
    const cells = row.map((v) => v.trim())
    let en = cells[0] || ''
    let ru = cells[1] || ''
    if (cells.length === 1) {
      const parts = en.split(/\s*[—–]\s*|\s+-\s+/)
      en = parts.shift()!.trim()
      ru = parts.join(' — ').trim()
    }
    let forms = en.split(/\s*\|\s*/)
    if (cells.length >= 4 && !/[а-яё]/i.test(cells[1] + cells[2]) && /[а-яё]/i.test(cells[3])) {
      forms = cells.slice(0, 3)
      ru = cells[3]
    } else if (forms.length === 1 && /^[^/ ]+\s+\/\s+[^/ ]+\s+\/\s+[^/ ]+$/.test(en))
      forms = en.split(/\s+\/\s+/)
    if (forms.length === 3)
      return {
        type: 'irregular_verb',
        en: split(forms[0])[0],
        ru,
        forms: { v1: split(forms[0]), v2: split(forms[1]), v3: split(forms[2]) },
      }
    return {
      type: 'word',
      en,
      ru,
      ...(cells[2] ? { example: cells[2] } : {}),
      ...(cells[3] ? { prompts: { word: cells[3] } } : {}),
    }
  })
}
export function WordFields({
  word: w,
  change,
  personal = false,
  edit = false,
}: {
  word: Word
  change: (item: Word) => void
  personal?: boolean
  edit?: boolean
}) {
  function set(patch: Partial<Word>) {
    change({ ...w, ...patch })
  }
  const verb = w.type === 'irregular_verb'
  function type(v: boolean) {
    if (v === verb) return
    change({
      ...blank(v),
      en: w.en,
      ru: w.ru,
      draft_id: w.draft_id,
      forms: v ? { v1: [w.en], v2: [], v3: [] } : undefined,
    })
  }
  return (
    <div className="stack fieldset">
      {!edit && (
        <div className="segments">
          <button type="button" aria-pressed={!verb} onClick={() => type(false)}>
            Слово
          </button>
          <button type="button" aria-pressed={verb} onClick={() => type(true)}>
            Неправильный глагол
          </button>
        </div>
      )}
      {!verb ? (
        <label>
          По-английски
          <input
            lang="en"
            autoCapitalize="none"
            placeholder="Например, wheel"
            value={w.en}
            onChange={(e) => set({ en: e.target.value })}
          />
        </label>
      ) : (
        <div className="form-fields">
          {['v1', 'v2', 'v3'].map((f, i) => (
            <label key={f}>
              {formNames[f]}
              <input
                lang="en"
                autoCapitalize="none"
                placeholder={['go', 'went', 'gone'][i]}
                value={w.forms?.[f]?.join('/') || ''}
                onChange={(e) => {
                  const a = e.target.value.split('/')
                  set({ forms: { ...w.forms, [f]: a }, ...(i === 0 ? { en: a[0] } : {}) })
                }}
              />
            </label>
          ))}
        </div>
      )}
      <label>
        Значение по-русски
        <input
          placeholder={verb ? 'идти, ехать' : 'колесо'}
          value={w.ru}
          onChange={(e) => set({ ru: e.target.value })}
        />
      </label>
      {personal && (
        <small>Не знаешь перевод? Оставь поле пустым, и родитель сможет его заполнить.</small>
      )}
      {!personal && (
        <details className="extra">
          <summary>
            <PencilLine />
            Пример и варианты ответа
            <ChevronDown />
          </summary>
          <div className="stack tight">
            {verb ? (
              <small>Допустимые варианты формы укажите через «/», например learned/learnt.</small>
            ) : (
              <label>
                Другие верные ответы
                <input
                  value={w.answers?.join('/') || ''}
                  placeholder="Варианты через /"
                  onChange={(e) => set({ answers: e.target.value ? e.target.value.split('/') : [] })}
                />
              </label>
            )}
            <label>
              Пример
              <input
                placeholder="The front wheel is broken."
                value={w.example || ''}
                onChange={(e) => set({ example: e.target.value })}
              />
            </label>
            {(verb ? ['v1', 'v2', 'v3'] : ['word']).map((f) => (
              <label key={f}>
                Предложение с пропуском {verb ? f.toUpperCase() : ''}
                <input
                  placeholder="Вместо ответа поставьте ___"
                  value={w.prompts?.[f] || ''}
                  onChange={(e) => set({ prompts: { ...w.prompts, [f]: e.target.value } })}
                />
              </label>
            ))}
            <label>
              Транскрипция
              <input
                value={w.transcription || ''}
                onChange={(e) => set({ transcription: e.target.value })}
              />
            </label>
            <label>
              Пояснение
              <textarea
                rows={2}
                value={w.explanation || ''}
                onChange={(e) => set({ explanation: e.target.value })}
              />
            </label>
            <label>
              Метки через запятую
              <input
                value={w.tags?.join(',') || ''}
                onChange={(e) => set({ tags: e.target.value.split(',') })}
              />
            </label>
          </div>
        </details>
      )}
    </div>
  )
}
export function Paste({
  personal = false,
  onParse,
}: {
  personal?: boolean
  onParse: (w: Word[]) => void
}) {
  const [text, update] = useState('')
  const [error, warn] = useState('')
  function read(s: string, file = false) {
    try {
      const items = parseList(s, file)
      if (!items.length) throw Error('Вставьте хотя бы одну строку')
      if (items.length > (personal ? 30 : 300))
        throw Error('За раз можно добавить до ' + (personal ? 30 : 300) + ' строк')
      warn('')
      onParse(items)
    } catch (e) {
      warn((e as Error).message)
    }
  }
  return (
    <div className="stack tight">
      <label>
        Список слов
        <textarea
          rows={6}
          spellCheck={false}
          value={text}
          onChange={(e) => update(e.target.value)}
          placeholder={'wheel — колесо\nlook after — присматривать за\nwrite | wrote | written — писать'}
        />
      </label>
      <small>По одному слову в строке. Можно вставить столбцы из таблицы.</small>
      {error && (
        <div className="status" role="alert">
          {error}
        </div>
      )}
      <div className="actions">
        <button type="button" className="soft grow" onClick={() => read(text)}>
          <BookOpen />
          Разобрать список
        </button>
        {!personal && (
          <label className="button outline file">
            <FileUp />
            CSV
            <input
              type="file"
              accept=".csv,.tsv,.txt"
              onChange={async (e) => {
                const f = e.target.files?.[0]
                if (!f) return
                e.target.value = ''
                if (f.size > 1500000) {
                  warn('Файл больше 1,5 МБ')
                  return
                }
                try {
                  const s = new TextDecoder('utf-8', { fatal: true }).decode(await f.arrayBuffer())
                  update(s)
                  read(s, /\.csv$/i.test(f.name))
                } catch {
                  warn('Сохраните файл в кодировке UTF-8')
                }
              }}
            />
          </label>
        )}
      </div>
    </div>
  )
}
export function EditList({
  items,
  update,
  personal = false,
  errors = {},
  labels = {},
}: {
  items: Word[]
  update: (v: Word[]) => void
  personal?: boolean
  errors?: Record<number, string>
  labels?: Record<number, string>
}) {
  const [expanded, toggle] = useState(-1)
  return (
    <div className="stack tight edit-list">
      {items.map((w, i) => (
        <div key={i} className={'edit-row ' + (errors[i + 1] ? 'invalid' : '')}>
          <div className="spread">
            <strong>Строка {i + 1}</strong>
            <small>{labels[i + 1]}</small>
            <div className="row">
              <button
                type="button"
                aria-label={'Подробнее, строка ' + (i + 1)}
                className="icon"
                onClick={() => toggle(expanded === i ? -1 : i)}
              >
                <PencilLine />
              </button>
              <button
                type="button"
                className="icon"
                aria-label={'Удалить строку ' + (i + 1)}
                onClick={() => {
                  update(items.filter((_, j) => j !== i))
                  toggle(-1)
                }}
              >
                <Trash2 />
              </button>
            </div>
          </div>
          {expanded === i ? (
            <WordFields
              personal={personal}
              word={w}
              change={(word) => update(items.map((v, j) => (i === j ? word : v)))}
            />
          ) : (
            <div className="inline-word">
              {w.type === 'irregular_verb' ? (
                ['v1', 'v2', 'v3'].map((f) => (
                  <label key={f}>
                    {f.toUpperCase()}
                    <input
                      autoCapitalize="none"
                      value={w.forms?.[f]?.join('/') || ''}
                      onChange={(e) => {
                        const a = e.target.value.split('/')
                        update(
                          items.map((v, j) =>
                            i === j
                              ? {
                                  ...v,
                                  forms: { ...v.forms, [f]: a },
                                  ...(f === 'v1' ? { en: a[0] } : {}),
                                }
                              : v,
                          ),
                        )
                      }}
                    />
                  </label>
                ))
              ) : (
                <label>
                  Английский
                  <input
                    autoCapitalize="none"
                    value={w.en}
                    onChange={(e) =>
                      update(items.map((v, j) => (i === j ? { ...v, en: e.target.value } : v)))
                    }
                  />
                </label>
              )}
              <label>
                Значение
                <input
                  value={w.ru}
                  onChange={(e) =>
                    update(items.map((v, j) => (i === j ? { ...v, ru: e.target.value } : v)))
                  }
                />
              </label>
            </div>
          )}
          {errors[i + 1] && (
            <div role="alert" className="status">
              {errors[i + 1]}
            </div>
          )}
        </div>
      ))}
      <button type="button" className="soft" onClick={() => update([...items, blank()])}>
        <Plus />
        Ещё строка
      </button>
    </div>
  )
}
