import { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactElement, type ReactNode } from 'react'
import { ArrowRight, Check as Tick, ChevronDown, FolderOpen, LoaderCircle, TriangleAlert, X } from 'lucide-react'
import type { EngineError } from '../engine/client'
import { host } from '../engine/host'
import { explain, fileName } from '../engine/text'
import { dismissToast, useApp } from '../state/app'
import { cx, useLinger, useReduced } from './env'
import { morphing } from './morph'

export function Fade({ className, role, children }: { className?: string; role?: string; children: ReactNode }) {
  const [shown, leaving] = useLinger(children, 200)
  return shown ? <div className={cx('fade', className, leaving && 'leaving')} role={role} inert={leaving}>{shown}</div> : null
}
export function Reveal({ children }: { children: ReactNode }) {
  const [shown, leaving] = useLinger(children, 240), [moved, setMoved] = useState(false)
  useEffect(() => { if (!children) setMoved(true) }, [!!children])
  return shown ? <div className={cx('reveal', moved && 'moved', leaving && 'leaving')} inert={leaving}><div>{shown}</div></div> : null
}
export function Swap({ id, children }: { id: string; children: ReactNode }) {
  const last = useRef({ id, children }), [now, setNow] = useState(id), [past, setPast] = useState<{ id: string; children: ReactNode } | null>(null), [moved, setMoved] = useState(false)
  if (now !== id) { setNow(id); setPast(last.current); setMoved(true) }
  useLayoutEffect(() => { last.current = { id, children } })
  useEffect(() => { if (!past) return; const timer = setTimeout(() => setPast(null), 400); return () => clearTimeout(timer) }, [past])
  return <div className={cx('swap', moved && 'moved')}>{past && past.id !== id && <div key={past.id} className="leaving" inert aria-hidden>{past.children}</div>}<div key={id}>{children}</div></div>
}
const Glyph = ({ children }: { children: ReactElement }) => { const { displayName, name } = children.type as { displayName?: string; name?: string }; return <Swap id={displayName ?? name ?? 'icon'}>{children}</Swap> }

export function Button({ kind = 'plain', blocked, busy, onClick, children, icon, label, pressed, tip }: {
  kind?: 'primary' | 'plain' | 'quiet'; blocked?: string | null; busy?: boolean; onClick: () => void; children?: ReactNode; icon?: ReactElement; label?: string; pressed?: boolean; tip?: string
}) {
  const reduced = useReduced(), glyph = busy ? <LoaderCircle size={16} className="spin" /> : icon
  return (
    <button type="button" className={cx('button', kind, !children && 'only')} aria-label={label} aria-pressed={pressed} aria-disabled={!!blocked || undefined} aria-busy={busy || undefined} data-tip={blocked ?? tip ?? (children ? undefined : label)} data-now={blocked ? '' : undefined}
      onClick={(event) => { if (!blocked) onClick(); else if (!reduced) event.currentTarget.animate({ transform: ['none', 'translateX(-3px)', 'translateX(3px)', 'translateX(-2px)', 'none'] }, 240) }}>{glyph && <Glyph>{glyph}</Glyph>}{children}</button>
  )
}

export function Popover({ trigger, icon, label, className, tip, wide, begin, onOpen, children }: { trigger?: ReactNode; icon?: ReactElement; begin?: boolean; onOpen?: () => void; label: string; className?: string; tip?: string; wide?: boolean; children: (close: () => void) => ReactNode }) {
  const id = useId(), panel = useRef<HTMLDivElement>(null), opener = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [mounted, setMounted] = useState(false)
  useLayoutEffect(() => {
    if (open) { setMounted(true); return }
    const timer = setTimeout(() => setMounted(false), 360)
    return () => clearTimeout(timer)
  }, [open])
  useEffect(() => { if (mounted && open) panel.current!.querySelector<HTMLElement>('[aria-pressed=true], button, input, select')?.focus() }, [mounted])
  useEffect(() => { if (begin && !panel.current!.matches(':popover-open')) panel.current!.showPopover({ source: opener.current! }) }, [begin])
  const arrows = (event: KeyboardEvent) => {
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0
    if (!step || !(event.target instanceof HTMLButtonElement)) return
    const list = [...panel.current!.querySelectorAll<HTMLElement>('button')]
    list[(list.indexOf(event.target) + step + list.length) % list.length]?.focus()
    event.preventDefault()
  }
  return <>
    <button ref={opener} type="button" className={cx('opener', icon && 'only', className)} popoverTarget={id} aria-haspopup="dialog" aria-expanded={open} aria-label={icon && label} data-tip={tip ?? (icon && label)}>{icon ?? <>{trigger}<ChevronDown size={15} aria-hidden /></>}</button>
    <div ref={panel} id={id} popover="auto" role="dialog" aria-label={label} className={cx('popover', wide && 'wide')} onKeyDown={arrows}
      onToggle={(event) => { const next = event.newState === 'open'; setOpen(next); if (next) onOpen?.() }}>{mounted && children(() => panel.current?.hidePopover())}</div>
  </>
}

export const Said = ({ children }: { children: Array<string | false> | false | null }) => <p className="sr-only" role="status">{children && children.filter(Boolean).join(', ')}</p>

export function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: Array<{ value: T; label: string; name?: string; tip?: string }>; onChange: (value: T) => void }) {
  const at = options.findIndex((option) => option.value === value)
  const arrows = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key]
    if (!step) return
    event.preventDefault()
    const next = (Math.max(0, at) + step + options.length) % options.length
    onChange(options[next]!.value);
    (event.currentTarget.children[next] as HTMLElement).focus()
  }
  return <div className="segmented" role="radiogroup" aria-label={label} style={{ '--at': at, '--n': options.length } as CSSProperties} onKeyDown={arrows}>{options.map((option, index) => (
    <button key={option.value} type="button" role="radio" aria-checked={option.value === value} tabIndex={index === Math.max(0, at) ? 0 : -1} aria-label={option.name} data-tip={option.tip} onClick={() => onChange(option.value)}>{option.label}</button>
  ))}</div>
}

export function Thumb({ at, label, now, min, max, text, held, bubble, onHold, onMove, onStep, onDrop }: {
  at: number; label: string; now: number; min: number; max: number; text: string; held: boolean; bubble?: string; onHold: () => void; onMove: (clientX: number) => void; onStep: (step: -1 | 1 | 'first' | 'last') => void; onDrop: () => void
}) {
  const keys = (event: KeyboardEvent) => {
    const step = ({ ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, Home: 'first', End: 'last' } as const)[event.key as 'Home']
    if (step === undefined) return
    event.preventDefault(); onStep(step)
  }
  return <span className={cx('thumb', held && 'held')} role="slider" tabIndex={0} aria-label={label} aria-valuemin={min} aria-valuemax={max} aria-valuenow={now} aria-valuetext={text} style={{ left: `${at}%` }} onKeyDown={keys}
    onPointerDown={(event) => { if (event.button) return; event.stopPropagation(); event.currentTarget.setPointerCapture(event.pointerId); onHold() }} onPointerMove={(event) => { if (held) onMove(event.clientX) }}
    onPointerUp={onDrop} onLostPointerCapture={onDrop}>{bubble && <b aria-hidden>{bubble}</b>}</span>
}

export function Card({ className, label, shows, children }: { className?: string; label: string; shows?: string; children: ReactNode }) {
  const outer = useRef<HTMLElement>(null), inner = useRef<HTMLDivElement>(null), reduced = useReduced(), last = useRef(0), shown = useRef(shows)
  useEffect(() => {
    if (shown.current === shows) return
    shown.current = shows
    const card = outer.current!, box = card.closest('.side')!, top = card.offsetTop - 12
    if (shows && (top < box.scrollTop || top + Math.min(card.offsetHeight, 300) > box.scrollTop + box.clientHeight)) box.scrollTo({ top, behavior: reduced ? 'instant' : 'smooth' })
  }, [shows])
  useEffect(() => {
    const card = outer.current!
    let inside = false
    const enter = () => { inside = true }, leave = (event: FocusEvent) => { if (event.relatedTarget && !card.contains(event.relatedTarget as Node)) inside = false }
    const observer = new MutationObserver(() => { if (inside && document.activeElement === document.body) card.focus({ preventScroll: true }) })
    observer.observe(card, { childList: true, subtree: true })
    card.addEventListener('focusin', enter)
    card.addEventListener('focusout', leave)
    return () => { observer.disconnect(); card.removeEventListener('focusin', enter); card.removeEventListener('focusout', leave) }
  }, [])
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const next = Math.round(entry!.borderBoxSize[0]!.blockSize), before = last.current
      last.current = next
      if (before && next !== before && !reduced && !morphing()) outer.current!.animate([{ height: `${before}px` }, { height: `${next}px` }], { duration: 220, easing: 'cubic-bezier(.2,.8,.2,1)' })
    })
    observer.observe(inner.current!)
    return () => observer.disconnect()
  }, [reduced])
  return <section ref={outer} tabIndex={-1} className={cx('card', className)} aria-label={label}><div ref={inner}>{children}</div></section>
}

export function Choices<T extends string>({ value, options, onChange }: { value: T; options: Array<{ value: T; label: string; note?: string }>; onChange: (value: T) => void }) {
  return <div className="choices">{options.map((option) => (
    <button key={option.value} type="button" aria-pressed={option.value === value} onClick={() => onChange(option.value)}>
      <Tick size={16} aria-hidden /><span>{option.label}{option.note && <small>{option.note}</small>}</span>
    </button>
  ))}</div>
}

export function Rows({ items }: { items: Array<{ name: string; note?: string; blocked?: string | null; run: () => void }> }) {
  return <ul className="maps">{items.map(({ name, note, blocked, run }) => <li key={name}><button type="button" aria-disabled={!!blocked || undefined} data-tip={blocked ?? undefined} data-now={blocked ? '' : undefined} onClick={() => { if (!blocked) run() }}><strong>{name}</strong>{note && <small>{note}</small>}</button></li>)}</ul>
}

const Named = createContext<string | undefined>(undefined)
const WHOLE = /(\d{4}-\d\d-\d\d(?: – \d{4}-\d\d-\d\d)?|\d+행 \d+열|(?:연평균 속도|기간 이동거리|누적 이동거리|지도 서버)[^\s,.]*|[<−+]?\d[\d,.]* m{1,2}(?![a-z]))/
/** 날짜와 기간, 칸 번호, 단위가 붙은 수, 두 낱말로 된 이름은 줄이 바뀌어도 갈라지지 않는다. */
export const Whole = ({ children }: { children: string }) => children.split(WHOLE).map((part, at) => at % 2 ? <span key={at} className="whole">{part}</span> : part)
export function Field({ label, tip, error, children }: { label: string; tip?: string; error?: string | null; children: ReactNode }) {
  return <label className="field"><span data-tip={tip}>{label}</span><Named value={label}>{children}</Named><Reveal>{error && <em role="alert"><TriangleAlert size={14} aria-hidden />{error}</em>}</Reveal></label>
}
export function NumberInput({ value, onChange, min, max, step, unit, placeholder }: { value: number | null; onChange: (value: number | null) => void; min?: number; max?: number; step?: number; unit?: string; placeholder?: string }) {
  const [text, setText] = useState(value === null ? '' : String(value))
  useEffect(() => { if (Number(text) !== value || (text === '') !== (value === null)) setText(value === null ? '' : String(value)) }, [value])
  const type = (next: string) => {
    setText(next)
    const number = Number(next)
    onChange(next.trim() === '' || !Number.isFinite(number) || (min !== undefined && number < min) || (max !== undefined && number > max) || (step === 1 && !Number.isInteger(number)) ? null : number)
  }
  return <span className="number"><input inputMode="decimal" value={text} placeholder={placeholder} aria-invalid={text !== '' && value === null || undefined} onChange={(event) => type(event.target.value)} />{unit && <i>{unit}</i>}</span>
}
export function PathInput({ value, onChange, title, filter }: { value: string; onChange: (path: string) => void; title: string; filter: string }) {
  const pick = async () => { const paths = await host('dialog.open', { title, filter }); if (paths?.[0]) onChange(paths[0]) }
  const [editing, setEditing] = useState(false), label = useContext(Named), box = useRef<HTMLInputElement>(null)
  // 이름이 경로로 바뀌는 순간 선택이 풀린다. 다시 골라 두지 않으면 붙여 넣은 경로가 앞 경로 뒤에 이어 붙는다.
  useLayoutEffect(() => { if (editing) box.current!.select() }, [editing])
  return <span className="path-input"><input ref={box} aria-label={label} value={editing ? value : fileName(value)} data-tip={value || undefined} spellCheck={false} placeholder="파일 경로" onFocus={() => setEditing(true)} onBlur={() => setEditing(false)} onChange={(event) => onChange(event.target.value.trim().replace(/^["']|["']$/g, ''))} />
    <button type="button" aria-label={`${title} 고르기`} data-tip={`${title} 고르기`} onClick={() => void pick()}><FolderOpen size={16} aria-hidden /></button></span>
}
export function Check({ checked, onChange, children }: { checked: boolean; onChange: (checked: boolean) => void; children: ReactNode }) {
  return <label className="check"><input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} /><span>{children}</span></label>
}

export function Trouble({ error, children }: { error: Pick<EngineError, 'code' | 'message'>; children?: ReactNode }) {
  const text = explain(error)
  return <div className="trouble" role="alert"><strong><TriangleAlert size={16} aria-hidden />{text.title}</strong><p>{text.detail || text.action}</p>
    {children && <div className="row">{children}</div>}</div>
}

export function Tips() {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined, shown: Element | null = null
    const watch = new MutationObserver(() => {
      const text = shown?.isConnected && shown.getAttribute('data-tip')
      if (!text) return hide()
      if (box.current!.textContent !== text) box.current!.textContent = text
      place(shown!)
    })
    const hide = () => { clearTimeout(timer); watch.disconnect(); shown = null; if (box.current?.matches(':popover-open')) box.current.hidePopover() }
    const show = (target: Element) => {
      const text = target.getAttribute('data-tip')
      if (!text || !target.isConnected || target.ariaExpanded === 'true' && target.hasAttribute('popovertarget')) return
      hide()
      shown = target
      box.current!.textContent = text
      box.current!.showPopover()
      place(target)
      watch.observe(document.body, { subtree: true, childList: true, attributeFilter: ['data-tip'] })
    }
    const place = (target: Element) => {
      const tip = box.current!, at = target.getBoundingClientRect(), { width, height } = tip.getBoundingClientRect()
      const beside = !!target.closest('.nav.folded')
      tip.style.left = beside ? `${at.right + 12}px` : `${Math.max(8, Math.min(innerWidth - width - 8, at.left + at.width / 2 - width / 2))}px`
      tip.style.top = beside ? `${at.top + at.height / 2 - height / 2}px` : `${at.bottom + height + 14 > innerHeight ? at.top - height - 6 : at.bottom + 6}px`
    }
    const near = (event: Event) => (event.target instanceof Element ? event.target.closest('[data-tip]') : null)
    const over = (event: Event) => { const target = near(event); if (target === shown) return; hide(); if (target) timer = setTimeout(() => show(target), target.hasAttribute('data-now') ? 80 : 450) }
    // 창이 뜨는 중에 초점이 옮겨지면 그 자리에서는 다른 창을 띄울 수 없어 한 박자 미룬다.
    const focus = (event: Event) => { const target = near(event); if (!target?.matches(':focus-visible')) return; hide(); timer = setTimeout(() => show(target)) }
    const press = (event: Event) => { const target = near(event); if (target?.hasAttribute('data-now')) show(target); else hide() }
    const events: Array<[string, (event: Event) => void]> = [['pointerover', over], ['focusin', focus], ['focusout', hide], ['click', press], ['keydown', (event) => { if ((event as unknown as KeyboardEvent).key === 'Escape') hide() }]]
    events.forEach(([name, listener]) => document.addEventListener(name, listener))
    return () => { hide(); events.forEach(([name, listener]) => document.removeEventListener(name, listener)) }
  }, [])
  return <div ref={box} popover="manual" role="tooltip" className="tip" />
}

export function Toasts() {
  const toasts = useApp((state) => state.toasts), [shown, setShown] = useState(toasts)
  useEffect(() => {
    const gone = shown.some((item) => !toasts.includes(item))
    if (!gone) { if (shown !== toasts) setShown(toasts); return }
    setShown([...shown, ...toasts.filter((item) => !shown.includes(item))])
    const timer = setTimeout(() => setShown(toasts), 420)
    return () => clearTimeout(timer)
  }, [toasts])
  return <div className="toasts" role="region" aria-label="알림">{shown.map((item) => (
    <div key={item.id} inert={!toasts.includes(item)} className={cx('toast', item.tone, !toasts.includes(item) && 'leaving')} role={item.tone === 'bad' ? 'alert' : 'status'}>
      <div><strong>{item.title}</strong>{item.detail && <p>{item.detail}</p>}</div>
      {item.action && <Button label={item.action.label} icon={item.action.folder ? <FolderOpen size={16} /> : <ArrowRight size={16} />} onClick={() => { item.action!.run(); dismissToast(item.id) }} />}
      <Button kind="quiet" label="알림 닫기" icon={<X size={16} />} onClick={() => dismissToast(item.id)} />
    </div>
  ))}</div>
}

export function Dialog({ open, title, children, onClose }: { open: boolean; title: string; children: ReactNode; onClose: () => void }) {
  const box = useRef<HTMLDialogElement>(null), [shown] = useLinger(open && { title, children }, 200)
  useEffect(() => { if (open && !box.current!.open) box.current!.showModal(); else if (!open) box.current!.close() }, [open])
  return <dialog ref={box} aria-label={shown ? shown.title : undefined} onCancel={(event) => { event.preventDefault(); onClose() }}>{shown && <><h2>{shown.title}</h2>{shown.children}</>}</dialog>
}

export const Mark = () => <svg className="mark" viewBox="0 0 24 24" aria-hidden><path d="M4 2.5a8 8 0 0 0 16 0M4 21.5a8 8 0 0 1 16 0" /><circle cx="12" cy="12" r="2.1" /></svg>
