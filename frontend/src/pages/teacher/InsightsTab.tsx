import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Lightbulb, RefreshCw, Sparkles, ThumbsUp, TrendingDown } from 'lucide-react'
import { toast } from 'sonner'
import { AiLabel } from '../../components/flags'
import { Button, Card, EmptyState, ErrorNote, Skeleton } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import { relativeTime } from '../../lib/format'

export function InsightsTab({ assignmentId, analysed }: { assignmentId: string; analysed: number }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['insights', assignmentId], queryFn: () => api().insights(assignmentId) })
  const gen = useMutation({
    mutationFn: () => api().generateInsights(assignmentId),
    onSuccess: (data) => {
      qc.setQueryData(['insights', assignmentId], data)
      toast.success('Insights ready')
    },
    onError: (err) => toast.error(errorMessage(err)),
  })

  if (q.isLoading) return <Skeleton className="h-72 rounded-xl" />
  if (q.isError) return <ErrorNote>{errorMessage(q.error)}</ErrorNote>
  const data = q.data

  if (!data) {
    return (
      <EmptyState
        icon={<Sparkles className="h-6 w-6" />}
        title="See what the whole class got wrong"
        body={
          analysed >= 2
            ? `AI reads the ${analysed} analysed submissions and finds the most common mistakes, so you know what to revisit in class.`
            : 'Insights need at least 2 submissions. Check back once more students have submitted.'
        }
        action={
          <Button icon={<Sparkles className="h-4 w-4" />} loading={gen.isPending} disabled={analysed < 2} onClick={() => gen.mutate()}>
            {gen.isPending ? 'Reading submissions…' : 'Generate insights'}
          </Button>
        }
      />
    )
  }

  const max = Math.max(1, data.basedOnCount)
  return (
    <div className="space-y-6">
      <Card className="p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <AiLabel />
          <Button variant="ghost" size="sm" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={gen.isPending} onClick={() => gen.mutate()}>
            Regenerate
          </Button>
        </div>
        <p className="mt-3 text-lg leading-relaxed">{data.summary}</p>
        <p className="mt-3 text-xs text-slate-500">
          Based on {data.basedOnCount} submissions · generated {relativeTime(data.generatedAt)}
        </p>
      </Card>

      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <Card className="p-6">
          <h3 className="flex items-center gap-2 font-semibold">
            <TrendingDown className="h-4 w-4 text-amber-500" /> Most common mistakes
          </h3>
          <ol className="mt-4 space-y-5">
            {data.commonMistakes.map((m, i) => (
              <li key={m.title} className="flex gap-4">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-amber-50 text-sm font-semibold text-amber-700 dark:bg-amber-950">{i + 1}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-3">
                    <p className="font-medium">{m.title}</p>
                    <p className="shrink-0 text-sm tabular-nums text-slate-500">
                      <span className="font-semibold text-slate-800 dark:text-slate-200">{m.count}</span> of {data.basedOnCount}
                    </p>
                  </div>
                  <div className="mt-1.5 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800">
                    <div className="h-full rounded-full bg-amber-400" style={{ width: `${(m.count / max) * 100}%` }} />
                  </div>
                  <p className="mt-1.5 text-sm text-slate-600 dark:text-slate-400">{m.detail}</p>
                </div>
              </li>
            ))}
          </ol>
        </Card>
        <div className="space-y-6">
          <Card className="p-6">
            <h3 className="flex items-center gap-2 font-semibold">
              <ThumbsUp className="h-4 w-4 text-emerald-500" /> What went well
            </h3>
            <ul className="mt-3 space-y-2 text-sm text-slate-600 dark:text-slate-400">
              {data.strengths.map((s) => (
                <li key={s} className="flex gap-2"><span className="text-emerald-500">•</span>{s}</li>
              ))}
            </ul>
          </Card>
          <Card className="border-brand-200 bg-brand-50/50 p-6 dark:border-brand-900 dark:bg-brand-500/5">
            <h3 className="flex items-center gap-2 font-semibold">
              <Lightbulb className="h-4 w-4 text-brand-600" /> For next class
            </h3>
            <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">{data.suggestion}</p>
          </Card>
        </div>
      </div>
    </div>
  )
}
