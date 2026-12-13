import { useState } from 'react'
import { BookOpenCheck, ChevronRight, Layers, PencilLine } from 'lucide-react'
import { Dialog } from '../shared'

export default function ModeGuide({ adult }: { adult: boolean }) {
  const [open, show] = useState(false)
  return (
    <>
      <button
        className="mode-guide"
        onClick={() => show(true)}
        aria-label="Как заниматься"
        aria-describedby="selected-mode"
        aria-haspopup="dialog"
      >
        <BookOpenCheck />
        Как заниматься
        <span id="selected-mode">{adult ? 'Взрослый режим' : 'Детский режим'}</span>
        <ChevronRight />
      </button>
      {open && (
        <Dialog title="Как заниматься" close={() => show(false)}>
          <div className="stack mode-explainer">
            <section className={adult ? '' : 'selected'}>
              <h3>
                <PencilLine /> Детский режим
              </h3>
              {!adult && <small>Сейчас включён</small>}
              <p>
                Прочитай слово и нажми «Попробовать». Напиши ответ по памяти и нажми «Проверить». Словик
                выделит ошибки.
              </p>
              <p>Если не помнишь слово, нажми «Не знаю». Оно вернётся на повторение.</p>
            </section>
            <section className={adult ? 'selected' : ''}>
              <h3>
                <Layers /> Взрослый режим
              </h3>
              {adult && <small>Сейчас включён</small>}
              <p>
                Вспомни перевод с английского на русский или наоборот. Нажми «Знаю» или «Не знаю» и
                сверься с ответом.
              </p>
              <p>После «Знаю» подтверди ответ кнопкой «Дальше» или нажми «Я ошибся».</p>
            </section>
            <p>
              Режим выбирает родитель. После дневного плана можно учить новые слова или повторять
              знакомые.
            </p>
            <button className="primary" onClick={() => show(false)}>
              Понятно
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}
