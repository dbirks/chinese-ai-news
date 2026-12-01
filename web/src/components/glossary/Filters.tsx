// D-033 glossary filter row: category chips (All + the four reader-facing categories — legacy
// values stay humanised in rows but are not offered as chips) and the List/Cards view switch
// (black = active, icon-only on phones).
import { GLOSSARY_CATEGORIES, categorySwatch } from '../../api/glossary'
import styles from './glossary.module.css'

export function CategoryChips({
  category,
  onPick,
}: {
  category: string
  onPick: (value: string) => void
}) {
  return (
    <div className={styles.chips} role="group" aria-label="Category">
      {GLOSSARY_CATEGORIES.map((chip) => {
        const active = category === chip.value
        return (
          <button
            key={chip.value}
            type="button"
            className={active ? styles.chipOn : styles.chip}
            aria-pressed={active}
            data-testid={`glossary-category-${chip.value || 'all'}`}
            onClick={() => onPick(chip.value)}
          >
            {chip.value ? (
              <span className={styles.swatch} style={{ background: categorySwatch(chip.value) }} aria-hidden="true" />
            ) : null}
            {chip.label}
          </button>
        )
      })}
    </div>
  )
}

function ListIcon() {
  return (
    <svg className={styles.viewIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M3 6h.01" />
      <path d="M3 12h.01" />
      <path d="M3 18h.01" />
      <path d="M8 6h13" />
      <path d="M8 12h13" />
      <path d="M8 18h13" />
    </svg>
  )
}

function CardsIcon() {
  return (
    <svg className={styles.viewIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <rect width="7" height="7" x="3" y="3" rx="1" />
      <rect width="7" height="7" x="14" y="3" rx="1" />
      <rect width="7" height="7" x="3" y="14" rx="1" />
      <rect width="7" height="7" x="14" y="14" rx="1" />
    </svg>
  )
}

export type GlossaryView = 'cards' | 'list'

export function ViewSwitch({ view, onChange }: { view: GlossaryView; onChange: (view: GlossaryView) => void }) {
  return (
    <div className={styles.view} role="group" aria-label="View">
      <button
        type="button"
        className={view === 'list' ? styles.viewBtnOn : styles.viewBtn}
        aria-pressed={view === 'list'}
        aria-label="List" // the visible label is hidden on phones (icon-only switch)
        data-testid="glossary-view-list"
        onClick={() => onChange('list')}
      >
        <ListIcon />
        <span className={styles.viewLabel}>List</span>
      </button>
      <button
        type="button"
        className={view === 'cards' ? styles.viewBtnOn : styles.viewBtn}
        aria-pressed={view === 'cards'}
        aria-label="Cards"
        data-testid="glossary-view-cards"
        onClick={() => onChange('cards')}
      >
        <CardsIcon />
        <span className={styles.viewLabel}>Cards</span>
      </button>
    </div>
  )
}
