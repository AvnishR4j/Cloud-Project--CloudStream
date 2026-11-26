import { AlertTriangle, Check, CheckCircle2, CircleDashed, Clock, FileCheck2, Fingerprint, Loader2, ShieldCheck, Upload, XCircle } from 'lucide-react'
import { lateLabel } from '../lib/format'
import type { Grade, PipelineStatus, Version } from '../lib/types'
import { Badge, cn } from './ui'

const IN_PROGRESS: PipelineStatus[] = ['UPLOADED', 'CHECKED', 'RECORDED']

export function isProcessing(v?: Version | null) {
  return Boolean(v && IN_PROGRESS.includes(v.pipelineStatus))
}

/** One chip that answers "where does this submission stand?" in plain words. */
export function SubmissionChip({ version, grade, released }: { version: Version | null; grade?: Grade | null; released?: boolean }) {
  if (!version) return <Badge tone="slate" icon={<CircleDashed className="h-3 w-3" />}>Not submitted</Badge>
  if (version.pipelineStatus === 'REJECTED') return <Badge tone="red" icon={<XCircle className="h-3 w-3" />}>Rejected</Badge>
  if (version.pipelineStatus === 'UPLOADED' || version.pipelineStatus === 'CHECKED')
    return <Badge tone="blue" icon={<Loader2 className="h-3 w-3 animate-spin" />}>Checking</Badge>
  if (grade && (released ?? Boolean(grade.releasedAt)))
    return <Badge tone="brand" icon={<CheckCircle2 className="h-3 w-3" />}>Graded</Badge>
  if (version.late) return <Badge tone="amber" icon={<Clock className="h-3 w-3" />}>{lateLabel(version.minutesLate)}</Badge>
  return <Badge tone="green" icon={<Check className="h-3 w-3" />}>{version.inGrace ? 'On time (grace)' : 'On time'}</Badge>
}

const STEPS: { key: PipelineStatus; label: string; icon: typeof Upload }[] = [
  { key: 'UPLOADED', label: 'Uploaded', icon: Upload },
  { key: 'CHECKED', label: 'Checked', icon: FileCheck2 },
  { key: 'RECORDED', label: 'Recorded', icon: Fingerprint },
  { key: 'ANALYSED', label: 'Done', icon: ShieldCheck },
]

/** Live four-step bar that fills as the cloud pipeline progresses. */
export function PipelineSteps({ status, reason }: { status: PipelineStatus; reason?: string }) {
  if (status === 'REJECTED') {
    return (
      <div className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <div>
          <p className="font-medium">This file wasn't accepted</p>
          <p className="mt-0.5">{reason ?? 'Please upload a valid PDF.'} It does not count as a submission.</p>
        </div>
      </div>
    )
  }
  const reached = STEPS.findIndex((s) => s.key === status)
  return (
    <ol className="grid grid-cols-4 gap-2" aria-label="Processing steps">
      {STEPS.map((step, i) => {
        const done = i <= reached
        const active = i === reached + 1
        const Icon = step.icon
        return (
          <li key={step.key} className="flex flex-col gap-2">
            <div className={cn('h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800')}>
              <div
                className={cn(
                  'h-full rounded-full transition-all duration-500',
                  done ? 'w-full bg-brand-600' : active ? 'w-1/2 animate-pulse bg-brand-300' : 'w-0',
                )}
              />
            </div>
            <div className={cn('flex items-center gap-1.5 text-xs font-medium', done ? 'text-slate-900 dark:text-slate-100' : 'text-slate-400')}>
              {active ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Icon className="h-3.5 w-3.5" />}
              {step.label}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
