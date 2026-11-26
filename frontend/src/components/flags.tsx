import { Copy, EyeOff, Sparkles } from 'lucide-react'
import type { Version } from '../lib/types'
import { cn } from './ui'

export const SIM_FLAG = 0.9
export const SIM_REVIEW = 0.8

export function pct(score?: number) {
  return `${Math.round((score ?? 0) * 100)}%`
}

/** Level decided by the backend (thresholds are a deploy setting); falls back to the defaults. */
export function simLevel(v?: Version | null): 'flag' | 'review' | 'none' {
  const sim = v?.similarity
  if (!sim || sim.status !== 'ready') return 'none'
  if (sim.level) return sim.level
  const score = sim.score ?? 0
  return score >= SIM_FLAG ? 'flag' : score >= SIM_REVIEW ? 'review' : 'none'
}

export function isFlagged(v?: Version | null) {
  return Boolean(v?.ai?.injection.flag || simLevel(v) === 'flag')
}

/** Small icons for the submissions table. Tooltip says what each means. */
export function FlagIcons({ version }: { version: Version | null }) {
  if (!version) return null
  const inj = version.ai?.injection.flag
  const score = version.similarity?.score ?? 0
  const level = simLevel(version)
  if (!inj && level === 'none') return null
  return (
    <span className="inline-flex items-center gap-1.5">
      {inj ? (
        <span title="Hidden instructions found in this PDF" className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-red-50 text-red-600 dark:bg-red-950">
          <EyeOff className="h-3.5 w-3.5" />
          <span className="sr-only">Hidden instructions found</span>
        </span>
      ) : null}
      {level !== 'none' ? (
        <span
          title={`${pct(score)} similar to ${version.similarity?.matchName ?? 'another submission'}`}
          className={cn(
            'inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[11px] font-semibold tabular-nums',
            level === 'flag' ? 'bg-red-50 text-red-600 dark:bg-red-950' : 'bg-amber-50 text-amber-700 dark:bg-amber-950',
          )}
        >
          <Copy className="h-3 w-3" />
          {pct(score)}
        </span>
      ) : null}
    </span>
  )
}

export function AiLabel({ className }: { className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 text-[11px] font-semibold text-violet-700 ring-1 ring-inset ring-violet-600/20 dark:bg-violet-500/10 dark:text-violet-300', className)}>
      <Sparkles className="h-3 w-3" /> AI draft
    </span>
  )
}
