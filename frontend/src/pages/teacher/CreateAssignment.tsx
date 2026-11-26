import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Check, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, ErrorNote, Field, Input, Modal, Textarea, cn } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import type { RubricRow } from '../../lib/types'

const STEPS = ['Details', 'Deadline', 'Rubric'] as const

function defaultDue(): { date: string; time: string } {
  const d = new Date(Date.now() + 7 * 86_400_000)
  const ist = new Date(d.getTime() + 5.5 * 3_600_000)
  return { date: ist.toISOString().slice(0, 10), time: '23:59' }
}

/** IST date + time -> UTC ISO string */
function toUtc(date: string, time: string): string {
  return new Date(`${date}T${time}:00+05:30`).toISOString()
}

export function CreateAssignmentDialog({ classId, open, onOpenChange }: { classId: string; open: boolean; onOpenChange(o: boolean): void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [step, setStep] = useState(0)
  const [title, setTitle] = useState('')
  const [instructions, setInstructions] = useState('')
  const [{ date, time }, setDue] = useState(defaultDue)
  const [grace, setGrace] = useState(10)
  const [allowLate, setAllowLate] = useState(true)
  const [penalty, setPenalty] = useState(0)
  const [maxMarks, setMaxMarks] = useState(10)
  const [rubric, setRubric] = useState<RubricRow[]>([])
  const [error, setError] = useState('')

  const rubricTotal = rubric.reduce((s, r) => s + (Number(r.marks) || 0), 0)

  const reset = () => {
    setStep(0)
    setTitle('')
    setInstructions('')
    setDue(defaultDue())
    setGrace(10)
    setAllowLate(true)
    setPenalty(0)
    setMaxMarks(10)
    setRubric([])
    setError('')
  }

  const create = useMutation({
    mutationFn: () =>
      api().createAssignment(classId, {
        title: title.trim(),
        instructions: instructions.trim(),
        dueAt: toUtc(date, time),
        graceMinutes: grace,
        allowLate,
        latePenaltyPercent: allowLate ? penalty : 0,
        maxMarks,
        rubric: rubric.filter((r) => r.criterion.trim()),
      }),
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ['assignments'] })
      toast.success('Assignment published', { description: 'Students can see it now.' })
      onOpenChange(false)
      reset()
      navigate(`/t/a/${a.assignmentId}`)
    },
    onError: (err) => setError(errorMessage(err)),
  })

  const validate = (): string => {
    if (step === 0 && title.trim().length < 3) return 'Give the assignment a title (at least 3 characters).'
    if (step === 1 && new Date(toUtc(date, time)).getTime() <= Date.now()) return 'The deadline must be in the future.'
    if (step === 2 && rubric.some((r) => !r.criterion.trim())) return 'Name every rubric criterion, or remove the empty row.'
    if (step === 2 && rubric.length && rubricTotal !== maxMarks)
      return `Rubric marks add up to ${rubricTotal}, but the assignment is out of ${maxMarks}.`
    return ''
  }

  const next = () => {
    const problem = validate()
    setError(problem)
    if (problem) return
    if (step < STEPS.length - 1) setStep(step + 1)
    else create.mutate()
  }

  return (
    <Modal
      open={open}
      onOpenChange={(o) => {
        onOpenChange(o)
        if (!o) setTimeout(reset, 200)
      }}
      title="New assignment"
      className="max-w-xl"
    >
      <ol className="mb-6 flex items-center gap-2">
        {STEPS.map((s, i) => (
          <li key={s} className="flex flex-1 items-center gap-2">
            <span
              className={cn(
                'flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold',
                i < step ? 'bg-brand-600 text-white' : i === step ? 'bg-brand-50 text-brand-700 ring-2 ring-brand-600' : 'bg-slate-100 text-slate-400 dark:bg-slate-800',
              )}
            >
              {i < step ? <Check className="h-3.5 w-3.5" /> : i + 1}
            </span>
            <span className={cn('text-sm', i === step ? 'font-medium' : 'text-slate-500')}>{s}</span>
            {i < STEPS.length - 1 ? <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" /> : null}
          </li>
        ))}
      </ol>

      <div className="min-h-[260px] space-y-4">
        {step === 0 ? (
          <>
            <Field label="Title" htmlFor="title">
              <Input id="title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Lab 8: Messaging with SQS" autoFocus maxLength={120} />
            </Field>
            <Field label="Instructions" htmlFor="instructions" hint="Students see this exactly as written.">
              <Textarea id="instructions" rows={7} value={instructions} onChange={(e) => setInstructions(e.target.value)} placeholder="What should students submit, and how?" maxLength={5000} />
            </Field>
          </>
        ) : null}

        {step === 1 ? (
          <>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Due date" htmlFor="date">
                <Input id="date" type="date" value={date} onChange={(e) => setDue({ date: e.target.value, time })} />
              </Field>
              <Field label="Time (IST)" htmlFor="time">
                <Input id="time" type="time" value={time} onChange={(e) => setDue({ date, time: e.target.value })} />
              </Field>
            </div>
            <Field label="Grace period" htmlFor="grace" hint="Uploads within this window still count as on time.">
              <div className="flex items-center gap-2">
                <Input id="grace" type="number" min={0} max={1440} value={grace} onChange={(e) => setGrace(Number(e.target.value))} className="w-28" />
                <span className="text-sm text-slate-500">minutes</span>
              </div>
            </Field>
            <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={allowLate} onChange={(e) => setAllowLate(e.target.checked)} />
              <span>
                <span className="block text-sm font-medium">Accept late submissions</span>
                <span className="block text-xs text-slate-500">They're marked "Late by N min". If off, uploads close at the deadline plus grace.</span>
              </span>
            </label>
            {allowLate ? (
              <Field label="Late penalty" htmlFor="penalty" hint="Taken off a late student's marks when you grade. 0 means no penalty.">
                <div className="flex items-center gap-2">
                  <Input id="penalty" type="number" min={0} max={100} value={penalty} onChange={(e) => setPenalty(Math.min(100, Math.max(0, Number(e.target.value))))} className="w-28" />
                  <span className="text-sm text-slate-500">% of their marks</span>
                </div>
              </Field>
            ) : null}
          </>
        ) : null}

        {step === 2 ? (
          <>
            <Field label="Maximum marks" htmlFor="max">
              <Input id="max" type="number" min={1} max={1000} value={maxMarks} onChange={(e) => setMaxMarks(Number(e.target.value))} className="w-28" />
            </Field>
            <div>
              <div className="mb-2 flex items-center justify-between">
                <span className="text-sm font-medium text-slate-700 dark:text-slate-300">Rubric (optional)</span>
                {rubric.length ? (
                  <span className={cn('text-xs tabular-nums', rubricTotal === maxMarks ? 'text-emerald-600' : 'text-amber-600')}>
                    {rubricTotal} / {maxMarks} marks
                  </span>
                ) : null}
              </div>
              <div className="space-y-2">
                {rubric.map((r, i) => (
                  <div key={i} className="flex gap-2">
                    <Input
                      placeholder="Criterion, e.g. Correctness"
                      value={r.criterion}
                      onChange={(e) => setRubric(rubric.map((x, j) => (j === i ? { ...x, criterion: e.target.value } : x)))}
                    />
                    <Input
                      type="number"
                      min={0}
                      className="w-20"
                      aria-label="Marks"
                      value={r.marks}
                      onChange={(e) => setRubric(rubric.map((x, j) => (j === i ? { ...x, marks: Number(e.target.value) } : x)))}
                    />
                    <Button variant="ghost" size="md" aria-label="Remove criterion" onClick={() => setRubric(rubric.filter((_, j) => j !== i))}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                ))}
              </div>
              <Button
                variant="secondary"
                size="sm"
                className="mt-2"
                icon={<Plus className="h-4 w-4" />}
                onClick={() => setRubric([...rubric, { criterion: '', marks: Math.max(0, maxMarks - rubricTotal), description: '' }])}
                disabled={rubric.length >= 10}
              >
                Add criterion
              </Button>
              <p className="mt-2 text-xs text-slate-500">A rubric lets you mark by criterion and, later, lets AI draft feedback against it.</p>
            </div>
          </>
        ) : null}
      </div>

      {error ? <div className="mt-4"><ErrorNote>{error}</ErrorNote></div> : null}

      <div className="mt-6 flex justify-between">
        <Button variant="ghost" onClick={() => (step ? setStep(step - 1) : onOpenChange(false))}>
          {step ? 'Back' : 'Cancel'}
        </Button>
        <Button onClick={next} loading={create.isPending}>
          {step < STEPS.length - 1 ? 'Continue' : 'Publish'}
        </Button>
      </div>
    </Modal>
  )
}
