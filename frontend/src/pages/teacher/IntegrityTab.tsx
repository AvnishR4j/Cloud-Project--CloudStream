import { useQuery } from '@tanstack/react-query'
import { CheckCircle2, Copy, EyeOff, Link2, ShieldAlert } from 'lucide-react'
import { pct } from '../../components/flags'
import { Badge, Button, Card, ErrorNote, Skeleton, cn } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'

export function IntegrityTab({ assignmentId, onOpenStudent }: { assignmentId: string; onOpenStudent(id: string): void }) {
  const q = useQuery({ queryKey: ['integrity', assignmentId], queryFn: () => api().integrity(assignmentId), refetchInterval: 15_000 })

  if (q.isLoading) return <Skeleton className="h-72 rounded-xl" />
  if (q.isError || !q.data) return <ErrorNote>{errorMessage(q.error)}</ErrorNote>
  const r = q.data
  const aiOff = Object.keys(r.aiStatus).length > 0 && !r.aiStatus.ready

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
      <div className="space-y-6">
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4 dark:border-slate-800">
            <div>
              <h3 className="flex items-center gap-2 font-semibold">
                <Copy className="h-4 w-4 text-slate-400" /> Possible copying
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">Pairs of submissions whose content is very similar. Compared {r.comparedCount} submissions.</p>
            </div>
            {r.pairs.length ? <Badge tone={r.pairs.some((p) => p.level === 'flag') ? 'red' : 'amber'}>{r.pairs.length} pairs</Badge> : null}
          </div>
          {r.pairs.length === 0 ? (
            <p className="px-5 py-8 text-center text-sm text-slate-500">
              {aiOff ? 'Similarity checks need AI, which is off for this deployment.' : `No pairs above ${pct(r.thresholds.review)} similarity.`}
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">
              {r.pairs.map((p) => (
                <li key={`${p.a.studentId}-${p.b.studentId}`} className="flex flex-wrap items-center gap-4 px-5 py-3.5">
                  <div className="w-28 shrink-0">
                    <p className={cn('text-lg font-semibold tabular-nums', p.level === 'flag' ? 'text-red-600' : 'text-amber-600')}>{pct(p.score)}</p>
                    <div className="mt-1 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800">
                      <div className={cn('h-full rounded-full', p.level === 'flag' ? 'bg-red-500' : 'bg-amber-500')} style={{ width: pct(p.score) }} />
                    </div>
                  </div>
                  <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 text-sm">
                    <Button variant="secondary" size="sm" onClick={() => onOpenStudent(p.a.studentId)}>{p.a.name}</Button>
                    <span className="text-slate-400">and</span>
                    <Button variant="secondary" size="sm" onClick={() => onOpenStudent(p.b.studentId)}>{p.b.name}</Button>
                  </div>
                  <span className="text-xs text-slate-500">{p.level === 'flag' ? 'Likely copied' : 'Worth a look'}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4 dark:border-slate-800">
            <div>
              <h3 className="flex items-center gap-2 font-semibold">
                <EyeOff className="h-4 w-4 text-slate-400" /> Hidden instructions
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">Text inside a PDF that tries to instruct the AI grader, often in white or tiny font.</p>
            </div>
            {r.injections.length ? <Badge tone="red">{r.injections.length} found</Badge> : null}
          </div>
          {r.injections.length === 0 ? (
            <p className="px-5 py-8 text-center text-sm text-slate-500">None found.</p>
          ) : (
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">
              {r.injections.map((i) => (
                <li key={i.studentId} className="px-5 py-4">
                  <div className="flex items-center justify-between gap-3">
                    <p className="font-medium">{i.name} <span className="text-xs font-normal text-slate-500">v{i.version}</span></p>
                    <Button variant="secondary" size="sm" onClick={() => onOpenStudent(i.studentId)}>Open</Button>
                  </div>
                  {i.evidence.slice(0, 2).map((e) => (
                    <p key={e} className="mt-2 rounded-md bg-red-50 px-3 py-2 font-mono text-xs italic text-red-900 dark:bg-red-950/60 dark:text-red-200">"{e}"</p>
                  ))}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="space-y-4">
        <Card className={cn('p-5', r.ledger.intact ? '' : 'border-red-300')}>
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Link2 className="h-4 w-4 text-slate-400" /> Submission ledger
          </h3>
          {r.ledger.intact ? (
            <p className="mt-3 flex items-center gap-2 text-emerald-700 dark:text-emerald-400">
              <CheckCircle2 className="h-5 w-5" /> <span className="font-semibold">Intact</span>
            </p>
          ) : (
            <p className="mt-3 flex items-center gap-2 text-red-600">
              <ShieldAlert className="h-5 w-5" /> <span className="font-semibold">Broken at entry #{r.ledger.brokenAt}</span>
            </p>
          )}
          <p className="mt-1 text-xs text-slate-500">
            {r.ledger.length} entries in this class's hash chain. Every entry includes the previous one's hash, so any edit to a past record
            would show up here.
          </p>
        </Card>
        <Card className="p-5 text-xs text-slate-500">
          <p className="font-medium text-slate-700 dark:text-slate-300">How to read this</p>
          <p className="mt-1.5">
            Similarity compares the meaning of whole answers, not exact words, so reworded copies still show up. {pct(r.thresholds.flag)} and above is
            likely copied; {pct(r.thresholds.review)} to {pct(r.thresholds.flag)} is worth a look.
          </p>
          {r.baseline != null ? (
            <p className="mt-1.5">
              Two independent answers in this class are typically <span className="font-semibold text-slate-700 dark:text-slate-300">{pct(r.baseline)}</span> similar,
              because they answer the same questions.
            </p>
          ) : null}
          <p className="mt-1.5">Flags are prompts for your judgement, never automatic penalties.</p>
        </Card>
      </div>
    </div>
  )
}
