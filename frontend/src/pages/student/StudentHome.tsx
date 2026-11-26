import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowRight, CalendarClock, CheckCircle2, Inbox, Send, Users } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { PageHeader } from '../../components/AppShell'
import { SubmissionChip } from '../../components/status'
import { Button, Card, EmptyState, ErrorNote, Input, Skeleton, cn } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { countdown, formatDateTime } from '../../lib/format'
import { useNow } from '../../lib/hooks'
import type { Assignment } from '../../lib/types'

function JoinClass() {
  const { refresh } = useAuth()
  const [code, setCode] = useState('')
  const join = useMutation({
    mutationFn: () => api().joinClass(code),
    onSuccess: async (res) => {
      toast.success(`Joined ${res.name}`)
      await refresh()
    },
  })
  return (
    <EmptyState
      icon={<Users className="h-6 w-6" />}
      title="Join your class"
      body="Enter the 6-letter code your teacher shared. You only need to do this once."
      action={
        <form
          className="flex w-full max-w-xs flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            join.mutate()
          }}
        >
          <div className="flex gap-2">
            <Input
              value={code}
              onChange={(e) => setCode(e.target.value.toUpperCase().slice(0, 6))}
              placeholder="ABC123"
              className="text-center font-mono tracking-[0.3em]"
              aria-label="Class code"
            />
            <Button type="submit" loading={join.isPending} disabled={code.length !== 6}>
              Join
            </Button>
          </div>
          {join.isError ? <ErrorNote>{errorMessage(join.error)}</ErrorNote> : null}
        </form>
      }
    />
  )
}

function AssignmentRow({ a, now }: { a: Assignment; now: number }) {
  const left = countdown(a.dueAt, now)
  const urgent = left !== null && new Date(a.dueAt).getTime() - now < 24 * 3_600_000
  const mine = a.mine!
  return (
    <Link to={`/s/a/${a.assignmentId}`} className="group block">
      <Card className="flex items-center gap-4 px-5 py-4 transition group-hover:border-brand-300 group-hover:shadow-sm">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{a.title}</p>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-500">
            <span className="inline-flex items-center gap-1">
              <CalendarClock className="h-3.5 w-3.5" />
              Due {formatDateTime(a.dueAt)}
            </span>
            {!mine.submitted && left ? (
              <span className={cn('font-medium', urgent ? 'text-amber-600' : 'text-slate-600 dark:text-slate-300')}>{left} left</span>
            ) : null}
            {mine.grade ? (
              <span className="font-medium text-slate-700 dark:text-slate-200">
                {mine.grade.marks} / {a.maxMarks}
              </span>
            ) : null}
          </p>
        </div>
        <SubmissionChip version={mine.latest} grade={mine.grade} />
        <ArrowRight className="h-4 w-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-brand-600" />
      </Card>
    </Link>
  )
}

function Group({ title, count, items, now, empty }: { title: string; count: number; items: Assignment[]; now: number; empty?: string }) {
  if (!items.length && !empty) return null
  return (
    <section>
      <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-700 dark:text-slate-300">
        {title}
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-500 dark:bg-slate-800">{count}</span>
      </h2>
      {items.length ? (
        <div className="space-y-2">
          {items.map((a) => (
            <AssignmentRow key={a.assignmentId} a={a} now={now} />
          ))}
        </div>
      ) : empty ? (
        <p className="rounded-xl border border-dashed border-slate-200 px-5 py-4 text-sm text-slate-500 dark:border-slate-800">{empty}</p>
      ) : null}
    </section>
  )
}

export default function StudentHome() {
  const { me } = useAuth()
  const now = useNow()
  const cls = me?.classes[0]
  const q = useQuery({
    queryKey: ['assignments', cls?.classId],
    queryFn: () => api().listAssignments(cls!.classId),
    enabled: Boolean(cls),
  })

  if (!cls) return <JoinClass />

  const all = q.data ?? []
  const due = all.filter((a) => !a.mine?.submitted)
  const submitted = all.filter((a) => a.mine?.submitted && !a.mine.grade)
  const graded = all.filter((a) => a.mine?.grade)

  return (
    <>
      <PageHeader title={`Hi ${me!.name.split(' ')[0]}`} subtitle={cls.name} />
      {me?.telegramAvailable && !me.telegramLinked ? (
        <Link
          to="/s/profile"
          className="mb-6 flex items-center gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900 transition hover:border-sky-300 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200"
        >
          <Send className="h-4 w-4 shrink-0" />
          <span className="flex-1">
            <span className="font-medium">Submit from Telegram.</span> Connect once and send PDFs straight from your phone, with reminders before deadlines.
          </span>
          <ArrowRight className="h-4 w-4" />
        </Link>
      ) : null}
      {q.isLoading ? (
        <div className="space-y-2">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-[76px] w-full rounded-xl" />
          ))}
        </div>
      ) : q.isError ? (
        <ErrorNote>{errorMessage(q.error)}</ErrorNote>
      ) : all.length === 0 ? (
        <EmptyState icon={<Inbox className="h-6 w-6" />} title="No assignments yet" body="When your teacher posts one, it will appear here with its deadline." />
      ) : (
        <div className="space-y-8">
          <Group title="To do" count={due.length} items={due} now={now} empty="You're all caught up." />
          <Group title="Submitted" count={submitted.length} items={submitted} now={now} />
          <Group title="Graded" count={graded.length} items={graded} now={now} />
          {due.length === 0 ? (
            <p className="flex items-center gap-2 text-sm text-emerald-700">
              <CheckCircle2 className="h-4 w-4" /> Nothing pending. Nice work.
            </p>
          ) : null}
        </div>
      )}
    </>
  )
}
