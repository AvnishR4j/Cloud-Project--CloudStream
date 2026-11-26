import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, CalendarClock, Clock, History, Lock, MessageSquareText } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { PageHeader } from '../../components/AppShell'
import { confetti } from '../../components/confetti'
import { Dropzone } from '../../components/Dropzone'
import { ReceiptCard, ReceiptDialog } from '../../components/receipt'
import { PipelineSteps, SubmissionChip, isProcessing } from '../../components/status'
import { Badge, Card, ErrorNote, Skeleton, cn } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import { countdown, formatBytes, formatDateTime, lateLabel, relativeTime } from '../../lib/format'
import { useNow } from '../../lib/hooks'
import type { Assignment, MySubmissions, Version } from '../../lib/types'

function DeadlineBanner({ a, now, submitted }: { a: Assignment; now: number; submitted: boolean }) {
  const left = countdown(a.dueAt, now)
  const graceEnd = new Date(a.dueAt).getTime() + a.graceMinutes * 60_000
  const closed = !left && !a.allowLate && now > graceEnd
  const urgent = left !== null && new Date(a.dueAt).getTime() - now < 24 * 3_600_000
  return (
    <div
      className={cn(
        'flex items-center gap-3 rounded-xl px-4 py-3 text-sm',
        closed
          ? 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
          : !left
            ? submitted
              ? 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
              : 'bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-200'
            : urgent
              ? 'bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-200'
              : 'bg-brand-50 text-brand-800 dark:bg-brand-500/10 dark:text-brand-200',
      )}
    >
      {closed ? <Lock className="h-4 w-4 shrink-0" /> : <Clock className="h-4 w-4 shrink-0" />}
      <span>
        {left ? (
          <>
            <span className="font-semibold tabular-nums">{left}</span> left · due {formatDateTime(a.dueAt)} IST
          </>
        ) : closed ? (
          <>Closed on {formatDateTime(a.dueAt)} IST. Late work is not accepted.</>
        ) : submitted ? (
          <>The deadline was {formatDateTime(a.dueAt)} IST.</>
        ) : (
          <>The deadline was {formatDateTime(a.dueAt)} IST. You can still submit, but it will be marked late.</>
        )}
        {a.graceMinutes && left ? <span className="opacity-75"> · {a.graceMinutes} min grace</span> : null}
      </span>
    </div>
  )
}

function VersionHistory({ versions, latest }: { versions: Version[]; latest: number | null }) {
  if (versions.length < 2) return null
  return (
    <details className="group mt-4">
      <summary className="flex cursor-pointer list-none items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-slate-800">
        <History className="h-3.5 w-3.5" /> {versions.length} uploads
      </summary>
      <ul className="mt-2 space-y-1.5">
        {versions.map((v) => (
          <li key={v.version} className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs dark:bg-slate-800/50">
            <span className="font-medium">
              v{v.version} {v.version === latest ? <Badge tone="brand" className="ml-1">Counts</Badge> : null}
            </span>
            <span className="text-slate-500">
              {v.pipelineStatus === 'REJECTED' ? 'Rejected' : `${formatDateTime(v.receivedAt)} · ${formatBytes(v.sizeBytes)}`}
            </span>
          </li>
        ))}
      </ul>
    </details>
  )
}

export default function StudentAssignment() {
  const { assignmentId = '' } = useParams()
  const qc = useQueryClient()
  const now = useNow(1000)
  const [progress, setProgress] = useState<number | null>(null)
  const [fileName, setFileName] = useState('')
  const [receiptOpen, setReceiptOpen] = useState(false)
  const [pendingVersion, setPendingVersion] = useState<number | null>(null)
  const announced = useRef<string | null>(null)
  const awaiting = useRef<number | null>(null) // version number we uploaded but haven't seen yet

  const aq = useQuery({ queryKey: ['assignment', assignmentId], queryFn: () => api().getAssignment(assignmentId) })
  const sq = useQuery<MySubmissions>({
    queryKey: ['mine', assignmentId],
    queryFn: () => api().mySubmissions(assignmentId),
    refetchInterval: (q) => {
      const vs = q.state.data?.versions ?? []
      if (awaiting.current !== null && !vs.some((v) => v.version === awaiting.current)) return 1000
      return vs.some((v) => isProcessing(v)) ? 1200 : false
    },
  })

  const versions = sq.data?.versions ?? []
  const newest = versions[0] ?? null
  const counted = versions.find((v) => v.version === sq.data?.latestVersion) ?? null

  // Celebrate once when a fresh upload is fully recorded.
  useEffect(() => {
    if (!newest || announced.current === newest.receiptId) return
    if (announced.current === 'pending' && (newest.pipelineStatus === 'RECORDED' || newest.pipelineStatus === 'ANALYSED')) {
      announced.current = newest.receiptId
      toast.success('Submission recorded', { description: `Receipt ${newest.receiptId}` })
      if (!newest.late) confetti()
      qc.invalidateQueries({ queryKey: ['assignments'] })
    }
    if (announced.current === 'pending' && newest.pipelineStatus === 'REJECTED') {
      announced.current = newest.receiptId
      toast.error("That file wasn't accepted", { description: newest.rejectReason })
    }
  }, [newest, qc])

  const upload = async (file: File) => {
    setFileName(file.name)
    setProgress(0)
    try {
      const ticket = await api().uploadUrl(assignmentId)
      await api().upload(ticket, file, setProgress)
      announced.current = 'pending'
      // S3 events take a moment to reach the pipeline; poll until this version appears.
      awaiting.current = ticket.version
      setPendingVersion(ticket.version)
      setTimeout(() => {
        awaiting.current = null
        setPendingVersion(null)
      }, 30_000)
      await sq.refetch()
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      setProgress(null)
    }
  }

  if (aq.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-72" />
        <Skeleton className="h-12 w-full" />
        <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
          <Skeleton className="h-64" />
          <Skeleton className="h-64" />
        </div>
      </div>
    )
  }
  if (aq.isError || !aq.data) return <ErrorNote>{errorMessage(aq.error)}</ErrorNote>

  const a = aq.data
  const grade = sq.data?.grade ?? a.mine?.grade ?? null
  const graceEnd = new Date(a.dueAt).getTime() + a.graceMinutes * 60_000
  const closed = Boolean(grade) || (!a.allowLate && now > graceEnd)
  const waitingForEvent = pendingVersion !== null && !versions.some((v) => v.version === pendingVersion)
  const processing = isProcessing(newest) || waitingForEvent
  const showRejected = newest?.pipelineStatus === 'REJECTED'
  const accepted = counted && counted.pipelineStatus !== 'REJECTED' ? counted : null

  return (
    <>
      <PageHeader
        back={
          <Link to="/s" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900 dark:hover:text-white">
            <ArrowLeft className="h-4 w-4" /> My work
          </Link>
        }
        title={a.title}
        subtitle={
          <span className="inline-flex items-center gap-1.5">
            <CalendarClock className="h-4 w-4" /> Due {formatDateTime(a.dueAt)} IST · {a.maxMarks} marks
          </span>
        }
      />

      <div className="mb-6">
        <DeadlineBanner a={a} now={now} submitted={Boolean(accepted)} />
      </div>
      <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <div className="order-2 space-y-6 lg:order-1">
          <Card className="p-6">
            <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300">Instructions</h2>
            <p className="mt-3 whitespace-pre-line text-[15px] leading-relaxed text-slate-700 dark:text-slate-300">
              {a.instructions || 'No extra instructions.'}
            </p>
          </Card>
          {a.rubric.length ? (
            <Card className="p-6">
              <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300">How it's marked</h2>
              <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
                {a.rubric.map((r) => (
                  <li key={r.criterion} className="flex items-start justify-between gap-4 py-2.5 text-sm">
                    <div>
                      <p className="font-medium">{r.criterion}</p>
                      {r.description ? <p className="text-slate-500">{r.description}</p> : null}
                    </div>
                    <span className="shrink-0 tabular-nums text-slate-600 dark:text-slate-400">{r.marks} marks</span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
        </div>

        <div className="order-1 space-y-4 lg:order-2">
          <Card className="p-5 lg:sticky lg:top-20">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold">Your work</h2>
              {sq.isLoading ? null : <SubmissionChip version={processing && newest && !waitingForEvent ? newest : accepted ?? (showRejected ? newest : null)} grade={grade} />}
            </div>

            {sq.isLoading ? (
              <Skeleton className="h-36" />
            ) : (
              <div className="space-y-4">
                {processing ? <PipelineSteps status={waitingForEvent || !newest ? 'UPLOADED' : newest.pipelineStatus} /> : null}
                {showRejected && !processing && newest ? <PipelineSteps status="REJECTED" reason={newest.rejectReason} /> : null}

                {accepted && !processing ? (
                  <>
                    <ReceiptCard version={accepted} onOpen={() => setReceiptOpen(true)} />
                    <p className="text-xs text-slate-500">
                      Submitted {relativeTime(accepted.receivedAt, now)}
                      {accepted.late ? <span className="text-amber-700"> · {lateLabel(accepted.minutesLate)}</span> : null}
                    </p>
                  </>
                ) : null}

                {closed ? (
                  !accepted ? (
                    <p className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-3 text-sm text-slate-600 dark:bg-slate-800/50">
                      <Lock className="h-4 w-4" /> Submissions are closed.
                    </p>
                  ) : null
                ) : processing ? null : (
                  <Dropzone
                    onFile={upload}
                    progress={progress}
                    fileName={fileName}
                    compact={Boolean(accepted)}
                    disabled={progress !== null}
                  />
                )}
                {accepted && !closed && !processing && progress === null ? (
                  <p className="text-xs text-slate-500">Replacing keeps the old version in your history. The newest accepted file counts.</p>
                ) : null}

                <VersionHistory versions={versions} latest={sq.data?.latestVersion ?? null} />
              </div>
            )}
          </Card>

          {grade ? (
            <Card className="overflow-hidden">
              <div className="flex items-center justify-between bg-brand-600 px-5 py-4 text-white">
                <span className="text-sm font-medium">Your grade</span>
                <span className="text-2xl font-semibold tabular-nums">
                  {grade.marks}
                  <span className="text-base font-normal text-brand-200"> / {a.maxMarks}</span>
                </span>
              </div>
              <div className="space-y-4 p-5">
                {grade.latePenalty ? (
                  <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
                    Late penalty: {grade.rawMarks} marks earned, minus {grade.latePenalty} for submitting after the deadline.
                  </p>
                ) : null}
                {grade.criteria.length ? (
                  <ul className="space-y-2 text-sm">
                    {grade.criteria.map((c) => {
                      const max = a.rubric.find((r) => r.criterion === c.criterion)?.marks ?? 0
                      return (
                        <li key={c.criterion}>
                          <div className="flex justify-between">
                            <span>{c.criterion}</span>
                            <span className="tabular-nums text-slate-500">
                              {c.marks} / {max}
                            </span>
                          </div>
                          <div className="mt-1 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800">
                            <div className="h-full rounded-full bg-brand-500" style={{ width: `${max ? (c.marks / max) * 100 : 0}%` }} />
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                ) : null}
                {grade.feedback ? (
                  <div className="rounded-lg bg-slate-50 p-3 text-sm leading-relaxed dark:bg-slate-800/50">
                    <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-slate-500">
                      <MessageSquareText className="h-3.5 w-3.5" /> Feedback
                    </p>
                    {grade.feedback}
                  </div>
                ) : null}
              </div>
            </Card>
          ) : null}
        </div>
      </div>

      <ReceiptDialog version={accepted} title={a.title} open={receiptOpen} onOpenChange={setReceiptOpen} />
    </>
  )
}
