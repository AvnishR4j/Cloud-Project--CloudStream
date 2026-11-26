import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowRight, CalendarClock, Check, ClipboardList, Copy, GraduationCap, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { PageHeader } from '../../components/AppShell'
import { Badge, Button, Card, EmptyState, ErrorNote, Field, Input, ProgressRing, Skeleton } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { countdown, formatDateTime } from '../../lib/format'
import { useNow } from '../../lib/hooks'
import type { Assignment } from '../../lib/types'
import { CreateAssignmentDialog } from './CreateAssignment'

function CreateClass() {
  const { refresh } = useAuth()
  const [name, setName] = useState('')
  const create = useMutation({
    mutationFn: () => api().createClass(name),
    onSuccess: async () => {
      toast.success('Class created')
      await refresh()
    },
  })
  return (
    <EmptyState
      icon={<GraduationCap className="h-6 w-6" />}
      title="Create your first class"
      body="You'll get a 6-letter join code to share with students."
      action={
        <form
          className="flex w-full max-w-sm flex-col gap-2 text-left"
          onSubmit={(e) => {
            e.preventDefault()
            create.mutate()
          }}
        >
          <Field label="Class name" htmlFor="cname">
            <Input id="cname" value={name} onChange={(e) => setName(e.target.value)} placeholder="UCS531 Cloud Computing · 3Q15" />
          </Field>
          <Button type="submit" loading={create.isPending} disabled={name.trim().length < 2}>
            Create class
          </Button>
          {create.isError ? <ErrorNote>{errorMessage(create.error)}</ErrorNote> : null}
        </form>
      }
    />
  )
}

function JoinCode({ code }: { code: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      onClick={async () => {
        await navigator.clipboard.writeText(code)
        setCopied(true)
        toast.success('Join code copied')
        setTimeout(() => setCopied(false), 1500)
      }}
      className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
      title="Copy join code"
    >
      <span className="text-slate-500">Join code</span>
      <span className="font-mono font-semibold tracking-widest">{code}</span>
      {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5 text-slate-400" />}
    </button>
  )
}

function AssignmentCard({ a, now }: { a: Assignment; now: number }) {
  const p = a.progress!
  const left = countdown(a.dueAt, now)
  return (
    <Link to={`/t/a/${a.assignmentId}`} className="group block">
      <Card className="flex h-full flex-col p-5 transition group-hover:border-brand-300 group-hover:shadow-sm">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="font-semibold leading-snug">{a.title}</p>
            <p className="mt-1 flex items-center gap-1 text-sm text-slate-500">
              <CalendarClock className="h-3.5 w-3.5" />
              {left ? `Due in ${left}` : `Closed ${formatDateTime(a.dueAt)}`}
            </p>
          </div>
          <ProgressRing value={p.submitted} total={p.students} />
        </div>
        <div className="mt-auto flex flex-wrap items-center gap-2 pt-5">
          <Badge tone="slate">{p.pending} pending</Badge>
          {p.late ? <Badge tone="amber">{p.late} late</Badge> : null}
          {p.flagged ? <Badge tone="red">{p.flagged} flagged</Badge> : null}
          {p.graded ? <Badge tone="brand">{p.graded} graded</Badge> : null}
          <ArrowRight className="ml-auto h-4 w-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-brand-600" />
        </div>
      </Card>
    </Link>
  )
}

export default function TeacherOverview() {
  const { me } = useAuth()
  const now = useNow()
  const [creating, setCreating] = useState(false)
  const cls = me?.classes[0]
  const q = useQuery({
    queryKey: ['assignments', cls?.classId],
    queryFn: () => api().listAssignments(cls!.classId),
    enabled: Boolean(cls),
    refetchInterval: 10_000,
  })

  if (!cls) return <CreateClass />

  const all = q.data ?? []
  const open = all.filter((a) => new Date(a.dueAt).getTime() > now)
  const closed = all.filter((a) => new Date(a.dueAt).getTime() <= now).reverse()

  return (
    <>
      <PageHeader
        title="Assignments"
        subtitle={cls.name}
        actions={
          <>
            {cls.joinCode ? <JoinCode code={cls.joinCode} /> : null}
            <Button icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>
              New assignment
            </Button>
          </>
        }
      />
      {q.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-40 rounded-xl" />
          ))}
        </div>
      ) : q.isError ? (
        <ErrorNote>{errorMessage(q.error)}</ErrorNote>
      ) : all.length === 0 ? (
        <EmptyState
          icon={<ClipboardList className="h-6 w-6" />}
          title="No assignments yet"
          body="Create your first one. It takes about a minute."
          action={<Button icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>New assignment</Button>}
        />
      ) : (
        <div className="space-y-8">
          {open.length ? (
            <section>
              <h2 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-300">Open</h2>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {open.map((a) => (
                  <AssignmentCard key={a.assignmentId} a={a} now={now} />
                ))}
              </div>
            </section>
          ) : null}
          {closed.length ? (
            <section>
              <h2 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-300">Past deadline</h2>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {closed.map((a) => (
                  <AssignmentCard key={a.assignmentId} a={a} now={now} />
                ))}
              </div>
            </section>
          ) : null}
        </div>
      )}
      <CreateAssignmentDialog classId={cls.classId} open={creating} onOpenChange={setCreating} />
    </>
  )
}
