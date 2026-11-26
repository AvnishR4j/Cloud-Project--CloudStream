import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, ExternalLink, EyeOff, FileX2, Fingerprint, SendHorizonal, Wand2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { AiLabel, pct, simLevel } from '../../components/flags'
import { SubmissionChip } from '../../components/status'
import { Badge, Button, ErrorNote, Field, Input, Sheet, Spinner, Textarea } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import { formatBytes, formatDateTime, lateLabel, pagesLabel, shortHash } from '../../lib/format'
import type { Assignment, RosterRow, Version } from '../../lib/types'

function PdfPreview({ assignmentId, studentId, version }: { assignmentId: string; studentId: string; version: number | null }) {
  const q = useQuery({
    queryKey: ['file', assignmentId, studentId, version],
    queryFn: () => api().fileUrl(assignmentId, studentId, version!),
    enabled: version !== null,
    staleTime: 4 * 60_000, // signed links last 5 minutes
  })
  if (version === null)
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-slate-500">
        <FileX2 className="h-8 w-8 text-slate-300" />
        No file submitted yet.
      </div>
    )
  if (q.isLoading) return <div className="flex h-full items-center justify-center"><Spinner /></div>
  if (q.isError) return <div className="p-6"><ErrorNote>{errorMessage(q.error)}</ErrorNote></div>
  return (
    <iframe title="Submission preview" src={`${q.data}#view=FitH`} className="h-full w-full bg-slate-100 dark:bg-slate-900" />
  )
}

function IntegrityAlerts({ v, onOpenStudent }: { v: Version; onOpenStudent(id: string): void }) {
  const inj = v.ai?.injection
  const sim = v.similarity
  const score = sim?.score ?? 0
  const level = simLevel(v)
  if (!inj?.flag && level === 'none') return null
  return (
    <div className="space-y-2">
      {inj?.flag ? (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm dark:border-red-900 dark:bg-red-950/60">
          <p className="flex items-center gap-1.5 font-semibold text-red-800 dark:text-red-200">
            <EyeOff className="h-4 w-4" /> Hidden instructions found in this PDF
          </p>
          {inj.evidence.slice(0, 2).map((e) => (
            <p key={e} className="mt-1.5 rounded bg-white/70 px-2 py-1 font-mono text-[11px] italic text-red-900 dark:bg-black/20 dark:text-red-200">
              "{e}"
            </p>
          ))}
          <p className="mt-1.5 text-xs text-red-700 dark:text-red-300">The AI draft did not follow them. Check the PDF before you grade.</p>
        </div>
      ) : null}
      {level !== 'none' && sim?.matchStudentId ? (
        <div
          className={
            level === 'flag'
              ? 'flex items-center gap-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm dark:border-red-900 dark:bg-red-950/60'
              : 'flex items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm dark:border-amber-900 dark:bg-amber-950/60'
          }
        >
          <Copy className="h-4 w-4 shrink-0" />
          <p className="flex-1">
            <span className="font-semibold">{pct(score)} similar</span> to {sim.matchName}'s submission
          </p>
          <Button variant="secondary" size="sm" onClick={() => onOpenStudent(sim.matchStudentId!)}>
            Open
          </Button>
        </div>
      ) : null}
    </div>
  )
}

export function ReviewSheet({
  assignment,
  row,
  open,
  onOpenChange,
  onNext,
  onOpenStudent,
}: {
  assignment: Assignment
  row: RosterRow | null
  open: boolean
  onOpenChange(o: boolean): void
  onNext(): void
  onOpenStudent(studentId: string): void
}) {
  const qc = useQueryClient()
  const accepted = useMemo(() => row?.versions.filter((v) => v.pipelineStatus !== 'REJECTED') ?? [], [row])
  const [version, setVersion] = useState<number | null>(null)
  const [scores, setScores] = useState<Record<string, number>>({})
  const [total, setTotal] = useState<number | ''>('')
  const [feedback, setFeedback] = useState('')

  useEffect(() => {
    if (!row) return
    setVersion(row.latest && row.latest.pipelineStatus !== 'REJECTED' ? row.latest.version : null)
    const g = row.grade
    setScores(Object.fromEntries((g?.criteria ?? []).map((c) => [c.criterion, Number(c.marks)])))
    setTotal(g ? Number(g.rawMarks ?? g.marks) : '')
    setFeedback(g?.feedback ?? '')
    // Reset only when a different student opens; the roster refreshes every 5 s and must not wipe typing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [row?.studentId])

  const hasRubric = assignment.rubric.length > 0
  const computed = hasRubric ? assignment.rubric.reduce((s, r) => s + (scores[r.criterion] ?? 0), 0) : Number(total || 0)
  const complete = hasRubric ? assignment.rubric.every((r) => scores[r.criterion] !== undefined) : total !== ''

  const save = useMutation({
    mutationFn: (release: boolean) =>
      api().saveGrade(assignment.assignmentId, row!.studentId, {
        feedback,
        release,
        ...(hasRubric
          ? { criteria: assignment.rubric.map((r) => ({ criterion: r.criterion, marks: scores[r.criterion] ?? 0 })) }
          : { marks: Number(total) }),
      }),
    onSuccess: (_g, release) => {
      qc.invalidateQueries({ queryKey: ['roster', assignment.assignmentId] })
      qc.invalidateQueries({ queryKey: ['assignment', assignment.assignmentId] })
      if (release) {
        toast.success(`Released to ${row!.name.split(' ')[0]}`)
        onNext()
      } else toast.success('Draft saved. Students cannot see it yet.')
    },
    onError: (err) => toast.error(errorMessage(err)),
  })

  const v = row?.versions.find((x) => x.version === version) ?? null
  const draft = v?.ai?.status === 'ready' ? v.ai.draft : undefined

  const applyDraft = () => {
    if (!draft || !v?.ai) return
    if (hasRubric) setScores(Object.fromEntries(draft.criteria.map((c) => [c.criterion, c.marks])))
    else setTotal(draft.draftMarks)
    setFeedback(v.ai.feedback ?? '')
    toast('AI draft copied into the form', { description: 'Edit anything before you release it.' })
  }

  return (
    <Sheet
      open={open}
      onOpenChange={onOpenChange}
      title={row?.name ?? ''}
      subtitle={row ? <span>{row.email}</span> : null}
      headerExtra={row ? <SubmissionChip version={row.latest} grade={row.grade} /> : null}
    >
      {row ? (
        <div className="grid h-full lg:grid-cols-[1fr_380px]">
          <div className="hidden min-h-0 border-r border-slate-200 lg:block dark:border-slate-800">
            <PdfPreview assignmentId={assignment.assignmentId} studentId={row.studentId} version={version} />
          </div>
          <div className="min-h-0 overflow-y-auto p-6">
            {v ? (
              <section className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold">Submission</h3>
                  {accepted.length > 1 ? (
                    <select
                      value={version ?? ''}
                      onChange={(e) => setVersion(Number(e.target.value))}
                      className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                      aria-label="Version"
                    >
                      {accepted.map((x) => (
                        <option key={x.version} value={x.version}>
                          v{x.version}
                          {x.version === row.latest?.version ? ' (latest)' : ''}
                        </option>
                      ))}
                    </select>
                  ) : null}
                </div>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800/50">
                  <dt className="text-slate-500">Received</dt>
                  <dd className="text-right font-medium">{formatDateTime(v.receivedAt, true)}</dd>
                  <dt className="text-slate-500">Timing</dt>
                  <dd className="text-right font-medium">{v.late ? <span className="text-amber-700">{lateLabel(v.minutesLate)}</span> : v.inGrace ? 'In grace period' : 'On time'}</dd>
                  <dt className="text-slate-500">File</dt>
                  <dd className="text-right font-medium">{pagesLabel(v.pages)} · {formatBytes(v.sizeBytes)}</dd>
                  <dt className="text-slate-500">Receipt</dt>
                  <dd className="text-right font-mono font-medium">{v.receiptId}</dd>
                  <dt className="flex items-center gap-1 text-slate-500"><Fingerprint className="h-3 w-3" /> SHA-256</dt>
                  <dd className="text-right font-mono font-medium" title={v.sha256}>{shortHash(v.sha256)}</dd>
                </dl>
                <a
                  className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline lg:hidden"
                  href="#"
                  onClick={async (e) => {
                    e.preventDefault()
                    window.open(await api().fileUrl(assignment.assignmentId, row.studentId, v.version), '_blank')
                  }}
                >
                  <ExternalLink className="h-3 w-3" /> Open PDF
                </a>
              </section>
            ) : (
              <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-500 dark:bg-slate-800/50">
                {row.latest?.pipelineStatus === 'REJECTED'
                  ? `Their last upload was rejected: ${row.latest.rejectReason}`
                  : 'This student has not submitted yet.'}
              </p>
            )}

            {v ? (
              <div className="mt-5">
                <IntegrityAlerts v={v} onOpenStudent={onOpenStudent} />
              </div>
            ) : null}

            {v && draft ? (
              <section className="mt-5 rounded-xl border border-violet-200 bg-violet-50/40 p-4 dark:border-violet-900 dark:bg-violet-950/20">
                <div className="flex items-center justify-between gap-2">
                  <AiLabel />
                  <span className="text-sm font-semibold tabular-nums">
                    {draft.draftMarks} <span className="font-normal text-slate-500">/ {assignment.maxMarks}</span>
                  </span>
                </div>
                {draft.summary ? <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">{draft.summary}</p> : null}
                <ul className="mt-3 space-y-2">
                  {draft.criteria.map((c) => (
                    <li key={c.criterion} className="text-xs">
                      <span className="font-medium text-slate-800 dark:text-slate-200">
                        {c.criterion} {c.marks}/{c.max}
                      </span>
                      <span className="text-slate-500"> · {c.reason}</span>
                    </li>
                  ))}
                </ul>
                <Button variant="secondary" size="sm" className="mt-3 w-full" icon={<Wand2 className="h-4 w-4" />} onClick={applyDraft}>
                  Use AI draft
                </Button>
                <p className="mt-2 text-[11px] text-slate-500">Students never see AI drafts. Only what you release.</p>
              </section>
            ) : v?.ai && v.ai.status !== 'ready' ? (
              <p className="mt-5 text-xs text-slate-500">
                {v.ai.status === 'off' && 'AI review is switched off for this deployment.'}
                {v.ai.status === 'unavailable' && 'The AI review could not run for this file. You can grade as normal.'}
                {v.ai.status === 'no_text' && 'No readable text in this PDF (it may be scanned), so there is no AI draft.'}
              </p>
            ) : null}

            <section className="mt-6 space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold">Grade</h3>
                {row.grade?.releasedAt ? <Badge tone="brand">Released</Badge> : row.grade ? <Badge tone="slate">Draft</Badge> : null}
              </div>
              {hasRubric ? (
                <div className="space-y-3">
                  {assignment.rubric.map((r) => (
                    <div key={r.criterion} className="flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-sm font-medium">{r.criterion}</p>
                        {r.description ? <p className="truncate text-xs text-slate-500">{r.description}</p> : null}
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5">
                        <Input
                          type="number"
                          min={0}
                          max={r.marks}
                          step={0.5}
                          className="h-9 w-20 text-right tabular-nums"
                          aria-label={`${r.criterion} marks`}
                          value={scores[r.criterion] ?? ''}
                          onChange={(e) => {
                            const n = e.target.value === '' ? undefined : Math.min(r.marks, Math.max(0, Number(e.target.value)))
                            setScores((s) => {
                              const copy = { ...s }
                              if (n === undefined) delete copy[r.criterion]
                              else copy[r.criterion] = n
                              return copy
                            })
                          }}
                        />
                        <span className="w-8 text-xs text-slate-500">/ {r.marks}</span>
                      </div>
                    </div>
                  ))}
                  <div className="flex items-center justify-between border-t border-slate-200 pt-3 text-sm font-semibold dark:border-slate-800">
                    <span>Total</span>
                    <span className="tabular-nums">{computed} / {assignment.maxMarks}</span>
                  </div>
                </div>
              ) : (
                <Field label="Marks" htmlFor="marks">
                  <div className="flex items-center gap-2">
                    <Input
                      id="marks"
                      type="number"
                      min={0}
                      max={assignment.maxMarks}
                      step={0.5}
                      className="w-24 tabular-nums"
                      value={total}
                      onChange={(e) => setTotal(e.target.value === '' ? '' : Number(e.target.value))}
                    />
                    <span className="text-sm text-slate-500">/ {assignment.maxMarks}</span>
                  </div>
                </Field>
              )}
              {(() => {
                const pct = assignment.latePenaltyPercent ?? 0
                const isLate = Boolean(row.latest?.late) && row.latest?.pipelineStatus !== 'REJECTED'
                if (!pct || !isLate) return null
                const cut = Math.round(computed * pct) / 100
                return (
                  <p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
                    Late submission: a {pct}% penalty is taken off when you save, so {computed} marks becomes {Math.round((computed - cut) * 100) / 100}.
                  </p>
                )
              })()}
              <Field label="Feedback for the student" htmlFor="feedback">
                <Textarea id="feedback" rows={6} value={feedback} onChange={(e) => setFeedback(e.target.value)} placeholder="What went well, and one thing to improve." />
              </Field>
              <div className="flex flex-wrap justify-end gap-2 pt-1">
                <Button variant="secondary" disabled={!complete} loading={save.isPending && save.variables === false} onClick={() => save.mutate(false)}>
                  Save draft
                </Button>
                <Button
                  icon={<SendHorizonal className="h-4 w-4" />}
                  disabled={!complete}
                  loading={save.isPending && save.variables === true}
                  onClick={() => save.mutate(true)}
                >
                  Approve and release
                </Button>
              </div>
              <p className="text-right text-xs text-slate-500">Students only see grades after you release them.</p>
            </section>
          </div>
        </div>
      ) : null}
    </Sheet>
  )
}
