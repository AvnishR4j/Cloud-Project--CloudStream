import { useMutation, useQuery } from '@tanstack/react-query'
import * as DropdownMenu from '@radix-ui/react-dropdown-menu'
import { ArrowLeft, BarChart3, Bell, ChevronDown, ChevronRight, Download, FileArchive, FileSpreadsheet, PlayCircle, Search, ShieldCheck, Table2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { PageHeader } from '../../components/AppShell'
import { FlagIcons } from '../../components/flags'
import { SubmissionChip } from '../../components/status'
import { Avatar, Button, Card, ErrorNote, Input, Skeleton, cn } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import { countdown, formatDateTime, relativeTime } from '../../lib/format'
import { downloadBlob, useNow } from '../../lib/hooks'
import type { RosterRow } from '../../lib/types'
import { InsightsTab } from './InsightsTab'
import { IntegrityTab } from './IntegrityTab'
import { ReviewSheet } from './ReviewSheet'

type Filter = 'all' | 'review' | 'pending' | 'late' | 'graded'
type Tab = 'submissions' | 'insights' | 'integrity'

const isSubmitted = (r: RosterRow) => Boolean(r.latest && r.latest.pipelineStatus !== 'REJECTED')
const needsReview = (r: RosterRow) => isSubmitted(r) && !r.grade?.releasedAt

function rank(r: RosterRow) {
  if (needsReview(r)) return 0
  if (!isSubmitted(r)) return 1
  return 2
}

function Stat({ label, value, tone }: { label: string; value: number | string; tone?: string }) {
  return (
    <div className="px-5 py-3">
      <p className="text-xs text-slate-500">{label}</p>
      <p className={cn('mt-0.5 text-xl font-semibold tabular-nums', tone)}>{value}</p>
    </div>
  )
}

export default function Workspace() {
  const { assignmentId = '' } = useParams()
  const now = useNow()
  const [tab, setTab] = useState<Tab>('submissions')
  const [filter, setFilter] = useState<Filter>('all')
  const [search, setSearch] = useState('')
  const [openId, setOpenId] = useState<string | null>(null)
  const seen = useRef<Map<string, string>>(new Map())
  const [fresh, setFresh] = useState<Set<string>>(new Set())

  const aq = useQuery({ queryKey: ['assignment', assignmentId], queryFn: () => api().getAssignment(assignmentId), refetchInterval: 5000 })
  const rq = useQuery({ queryKey: ['roster', assignmentId], queryFn: () => api().roster(assignmentId), refetchInterval: 5000 })

  // Highlight rows whose latest submission changed since the last refresh (the "live" moment in the demo).
  useEffect(() => {
    const rows = rq.data?.rows
    if (!rows) return
    const changed = new Set<string>()
    const first = seen.current.size === 0
    for (const r of rows) {
      const sig = `${r.latest?.receiptId ?? ''}:${r.latest?.pipelineStatus ?? ''}`
      const before = seen.current.get(r.studentId)
      if (!first && before !== undefined && before !== sig && r.latest) changed.add(r.studentId)
      seen.current.set(r.studentId, sig)
    }
    if (changed.size) {
      setFresh(changed)
      const names = rows.filter((r) => changed.has(r.studentId) && r.latest?.pipelineStatus === 'UPLOADED').map((r) => r.name)
      if (names.length) toast(`New submission from ${names.join(', ')}`)
      setTimeout(() => setFresh(new Set()), 2600)
    }
  }, [rq.data])

  const rows = useMemo(() => {
    const all = [...(rq.data?.rows ?? [])].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
    return all.filter((r) => {
      if (search && !r.name.toLowerCase().includes(search.toLowerCase())) return false
      if (filter === 'review') return needsReview(r)
      if (filter === 'pending') return !isSubmitted(r)
      if (filter === 'late') return Boolean(r.latest?.late)
      if (filter === 'graded') return Boolean(r.grade?.releasedAt)
      return true
    })
  }, [rq.data, filter, search])

  const all = rq.data?.rows ?? []
  const counts: Record<Filter, number> = {
    all: all.length,
    review: all.filter(needsReview).length,
    pending: all.filter((r) => !isSubmitted(r)).length,
    late: all.filter((r) => r.latest?.late).length,
    graded: all.filter((r) => r.grade?.releasedAt).length,
  }

  const openRow = all.find((r) => r.studentId === openId) ?? null
  const reviewQueue = [...all].filter(needsReview).sort((a, b) => a.name.localeCompare(b.name))
  const reviewNext = () => {
    const next = reviewQueue.find((r) => r.studentId !== openId)
    if (next) setOpenId(next.studentId)
    else {
      setOpenId(null)
      toast.success('All submissions reviewed')
    }
  }

  const remind = useMutation({
    mutationFn: () => api().remind(assignmentId),
    onSuccess: (r) =>
      toast.success(r.students ? `Reminder sent to ${r.students} students` : 'Everyone has submitted', {
        description: r.students ? `${r.telegram} on Telegram · ${r.email} by email` : undefined,
      }),
    onError: (err) => toast.error(errorMessage(err)),
  })

  if (aq.isLoading) return <Skeleton className="h-96 w-full rounded-xl" />
  if (aq.isError || !aq.data) return <ErrorNote>{errorMessage(aq.error)}</ErrorNote>
  const a = aq.data
  const p = a.progress
  const left = countdown(a.dueAt, now)

  const exportCsv = async () => {
    try {
      downloadBlob(await api().exportCsv(assignmentId), `${a.title.replace(/[^\w]+/g, '_')}_results.csv`)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  const exportZip = () => {
    const job = api().exportZip(assignmentId).then((r) => {
      const link = document.createElement('a')
      link.href = r.url
      link.download = `${a.title.replace(/[^\w]+/g, '_')}_submissions.zip`
      link.click()
      return r
    })
    toast.promise(job, {
      loading: 'Packing every submission into a ZIP…',
      success: (r) => `Downloaded ${r.files} PDF${r.files === 1 ? '' : 's'} with the results sheet`,
      error: (err) => errorMessage(err),
    })
  }

  return (
    <>
      <PageHeader
        back={
          <Link to="/t" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900 dark:hover:text-white">
            <ArrowLeft className="h-4 w-4" /> Assignments
          </Link>
        }
        title={a.title}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>Due {formatDateTime(a.dueAt)} IST{left ? ` · ${left} left` : ' · closed'}</span>
            <span className="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
              </span>
              Live
            </span>
          </span>
        }
        actions={
          <>
            <Button
              variant="secondary"
              icon={<Bell className="h-4 w-4" />}
              loading={remind.isPending}
              disabled={!counts.pending || !left}
              title={!left ? 'The deadline has passed' : undefined}
              onClick={() => remind.mutate()}
            >
              Remind pending
            </Button>
            <DropdownMenu.Root>
              <DropdownMenu.Trigger asChild>
                <Button variant="secondary" icon={<Download className="h-4 w-4" />}>
                  Export <ChevronDown className="-mr-1 h-4 w-4 opacity-60" />
                </Button>
              </DropdownMenu.Trigger>
              <DropdownMenu.Portal>
                <DropdownMenu.Content
                  align="end"
                  sideOffset={6}
                  className="z-50 w-64 rounded-xl border border-slate-200 bg-white p-1.5 shadow-lg dark:border-slate-800 dark:bg-slate-900"
                >
                  <ExportItem icon={<FileSpreadsheet className="h-4 w-4" />} title="Results sheet (CSV)" hint="Marks, receipts and timestamps" onSelect={exportCsv} />
                  <ExportItem icon={<FileArchive className="h-4 w-4" />} title="All submissions (ZIP)" hint="Latest PDF from each student + the sheet" onSelect={exportZip} />
                </DropdownMenu.Content>
              </DropdownMenu.Portal>
            </DropdownMenu.Root>
            <Button icon={<PlayCircle className="h-4 w-4" />} disabled={!reviewQueue.length} onClick={() => setOpenId(reviewQueue[0]?.studentId ?? null)}>
              Review next{reviewQueue.length ? ` (${reviewQueue.length})` : ''}
            </Button>
          </>
        }
      />

      {p ? (
        <Card className="mb-6 grid grid-cols-2 divide-slate-100 sm:grid-cols-5 sm:divide-x dark:divide-slate-800">
          <Stat label="Submitted" value={`${p.submitted} / ${p.students}`} />
          <Stat label="Pending" value={p.pending} />
          <Stat label="Late" value={p.late} tone={p.late ? 'text-amber-600' : undefined} />
          <Stat label="To review" value={counts.review} tone={counts.review ? 'text-brand-600' : undefined} />
          <Stat label="Graded" value={p.graded} />
        </Card>
      ) : null}

      <div className="mb-4 flex gap-1 border-b border-slate-200 dark:border-slate-800" role="tablist" aria-label="Workspace sections">
        {([
          ['submissions', 'Submissions', Table2, null],
          ['insights', 'Class insights', BarChart3, null],
          ['integrity', 'Integrity', ShieldCheck, p?.flagged || null],
        ] as [Tab, string, typeof Table2, number | null][]).map(([key, label, Icon, badge]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={cn(
              '-mb-px inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition',
              tab === key ? 'border-brand-600 text-brand-700 dark:text-brand-300' : 'border-transparent text-slate-500 hover:text-slate-900 dark:hover:text-white',
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
            {badge ? <span className="rounded-full bg-red-100 px-1.5 text-xs font-semibold text-red-700 dark:bg-red-950 dark:text-red-300">{badge}</span> : null}
          </button>
        ))}
      </div>

      {tab === 'insights' ? <InsightsTab assignmentId={assignmentId} analysed={all.filter((r) => r.latest?.ai?.status === 'ready').length} /> : null}
      {tab === 'integrity' ? <IntegrityTab assignmentId={assignmentId} onOpenStudent={setOpenId} /> : null}

      <Card className={cn('overflow-hidden', tab !== 'submissions' && 'hidden')}>
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <div className="flex flex-wrap gap-1" role="tablist" aria-label="Filter students">
            {([
              ['all', 'All'],
              ['review', 'To review'],
              ['pending', 'Pending'],
              ['late', 'Late'],
              ['graded', 'Graded'],
            ] as [Filter, string][]).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                aria-selected={filter === key}
                onClick={() => setFilter(key)}
                className={cn(
                  'rounded-md px-3 py-1.5 text-sm font-medium transition',
                  filter === key ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900' : 'text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800',
                )}
              >
                {label} <span className="ml-0.5 tabular-nums opacity-60">{counts[key]}</span>
              </button>
            ))}
          </div>
          <div className="relative ml-auto w-full sm:w-56">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input placeholder="Search students" value={search} onChange={(e) => setSearch(e.target.value)} className="h-9 pl-9" />
          </div>
        </div>

        {rq.isLoading ? (
          <div className="space-y-2 p-4">
            {[0, 1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-12" />
            ))}
          </div>
        ) : rq.isError ? (
          <div className="p-4"><ErrorNote>{errorMessage(rq.error)}</ErrorNote></div>
        ) : rows.length === 0 ? (
          <p className="px-6 py-12 text-center text-sm text-slate-500">No students match this filter.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-100 text-left text-xs font-medium uppercase tracking-wide text-slate-500 dark:border-slate-800">
                  <th className="px-4 py-2.5 font-medium">Student</th>
                  <th className="px-4 py-2.5 font-medium">Status</th>
                  <th className="px-4 py-2.5 font-medium">Submitted</th>
                  <th className="px-4 py-2.5 text-center font-medium">Version</th>
                  <th className="px-4 py-2.5 font-medium">Flags</th>
                  <th className="px-4 py-2.5 text-right font-medium">AI draft</th>
                  <th className="px-4 py-2.5 text-right font-medium">Marks</th>
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {rows.map((r) => (
                  <tr
                    key={r.studentId}
                    onClick={() => setOpenId(r.studentId)}
                    className={cn('group cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/40', fresh.has(r.studentId) && 'animate-highlight')}
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        <Avatar name={r.name} />
                        <div className="min-w-0">
                          <p className="truncate font-medium">{r.name}</p>
                          <p className="truncate text-xs text-slate-500">{r.email}</p>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <SubmissionChip version={r.latest} grade={r.grade} />
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-600 dark:text-slate-400" title={r.latest ? formatDateTime(r.latest.receivedAt, true) : undefined}>
                      {r.latest ? relativeTime(r.latest.receivedAt, now) : '—'}
                    </td>
                    <td className="px-4 py-3 text-center tabular-nums text-slate-600 dark:text-slate-400">{r.latest ? `v${r.latest.version}` : '—'}</td>
                    <td className="px-4 py-3">
                      <FlagIcons version={r.latest} />
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {r.latest?.ai?.draft ? (
                        <span className="italic text-violet-600 dark:text-violet-300" title="AI-suggested marks (not visible to the student)">
                          {r.latest.ai.draft.draftMarks}
                        </span>
                      ) : (
                        <span className="text-slate-300 dark:text-slate-600">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {r.grade ? (
                        <span className={r.grade.releasedAt ? 'font-medium' : 'italic text-slate-400'} title={r.grade.releasedAt ? 'Released' : 'Draft, not released'}>
                          {r.grade.marks} / {a.maxMarks}
                        </span>
                      ) : (
                        <span className="text-slate-300 dark:text-slate-600">—</span>
                      )}
                    </td>
                    <td className="pr-3">
                      <ChevronRight className="h-4 w-4 text-slate-300 group-hover:text-slate-500" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <ReviewSheet
        assignment={a}
        row={openRow}
        open={openRow !== null}
        onOpenChange={(o) => !o && setOpenId(null)}
        onNext={reviewNext}
        onOpenStudent={setOpenId}
      />
    </>
  )
}

function ExportItem({ icon, title, hint, onSelect }: { icon: React.ReactNode; title: string; hint: string; onSelect: () => void }) {
  return (
    <DropdownMenu.Item
      onSelect={onSelect}
      className="flex cursor-pointer items-start gap-3 rounded-lg px-3 py-2 outline-none data-[highlighted]:bg-slate-100 dark:data-[highlighted]:bg-slate-800"
    >
      <span className="mt-0.5 text-slate-500">{icon}</span>
      <span>
        <span className="block text-sm font-medium text-slate-900 dark:text-white">{title}</span>
        <span className="block text-xs text-slate-500">{hint}</span>
      </span>
    </DropdownMenu.Item>
  )
}
