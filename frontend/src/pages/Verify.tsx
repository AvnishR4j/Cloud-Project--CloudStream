import { useMutation } from '@tanstack/react-query'
import { CheckCircle2, FileSearch, Fingerprint, Link2, ShieldAlert, ShieldCheck, Upload } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Logo } from '../components/AppShell'
import { Button, Card, ErrorNote, Field, Input, Spinner, cn } from '../components/ui'
import { api, errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { cloudName } from '../lib/config'
import { formatBytes, formatDateTime, sha256Hex } from '../lib/format'
import type { VerifyResult } from '../lib/types'

export default function Verify() {
  const { me } = useAuth()
  const [params] = useSearchParams()
  const [receipt, setReceipt] = useState(params.get('r') ?? '')
  const [file, setFile] = useState<File | null>(null)
  const [fileHash, setFileHash] = useState<string | null>(null)
  const [hashing, setHashing] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  const check = useMutation<VerifyResult>({ mutationFn: () => api().verify(receipt) })

  const pickFile = async (f?: File | null) => {
    if (!f) return
    setFile(f)
    setHashing(true)
    setFileHash(await sha256Hex(f)) // computed here in the browser; the file is never uploaded
    setHashing(false)
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    check.mutate()
  }

  const result = check.data
  const matches = result && fileHash ? result.fileSha256 === fileHash : null
  const healthy = result ? result.entryValid && result.chain.intact : false

  return (
    <div className="min-h-screen">
      {!me ? (
        <header className="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950">
          <div className="mx-auto flex h-14 max-w-3xl items-center justify-between px-4">
            <Link to="/"><Logo /></Link>
            <Link to="/signin" className="text-sm font-medium text-brand-600 hover:underline">Sign in</Link>
          </div>
        </header>
      ) : null}
      <div className={cn('mx-auto max-w-2xl', me ? '' : 'px-4 py-12')}>
        <div className="mb-8 text-center">
          <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600 dark:bg-brand-500/10">
            <FileSearch className="h-6 w-6" />
          </span>
          <h1 className="mt-4 text-2xl font-semibold tracking-tight">Verify a submission</h1>
          <p className="mx-auto mt-2 max-w-md text-sm text-slate-500">
            Check when a file was submitted and that it hasn't changed since. Your file is checked on this device and never uploaded.
          </p>
        </div>

        <Card className="p-6">
          <form onSubmit={onSubmit} className="space-y-5">
            <Field label="Receipt ID" htmlFor="receipt">
              <Input
                id="receipt"
                value={receipt}
                onChange={(e) => setReceipt(e.target.value.toUpperCase())}
                placeholder="CS-XXXX-XXXX"
                className="font-mono tracking-wider"
                required
              />
            </Field>
            <Field label="The file (optional)" hint="Add the PDF to confirm it is the exact file that was submitted.">
              <button
                type="button"
                onClick={() => input.current?.click()}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault()
                  void pickFile(e.dataTransfer.files?.[0])
                }}
                className="flex w-full items-center gap-3 rounded-lg border-2 border-dashed border-slate-300 px-4 py-4 text-left text-sm hover:border-brand-400 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800/50"
              >
                <Upload className="h-5 w-5 shrink-0 text-slate-400" />
                {file ? (
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{file.name}</span>
                    <span className="block text-xs text-slate-500">
                      {formatBytes(file.size)} · {hashing ? 'Computing fingerprint…' : <span className="font-mono">{fileHash?.slice(0, 16)}…</span>}
                    </span>
                  </span>
                ) : (
                  <span className="text-slate-500">Drop the PDF here or click to choose</span>
                )}
              </button>
              <input ref={input} type="file" className="hidden" onChange={(e) => void pickFile(e.target.files?.[0])} />
            </Field>
            <Button type="submit" className="w-full" loading={check.isPending} disabled={hashing || receipt.length < 12}>
              Verify
            </Button>
          </form>
        </Card>

        {check.isError ? <div className="mt-6"><ErrorNote>{errorMessage(check.error)}</ErrorNote></div> : null}

        {hashing && result ? <div className="mt-6 flex justify-center"><Spinner /></div> : null}

        {result ? (
          <Card
            className={cn(
              'mt-6 overflow-hidden',
              matches === false || !healthy ? 'border-red-300 dark:border-red-900' : 'border-emerald-300 dark:border-emerald-900',
            )}
          >
            <div
              className={cn(
                'flex items-start gap-4 px-6 py-5',
                matches === false || !healthy ? 'bg-red-50 dark:bg-red-950/50' : 'bg-emerald-50 dark:bg-emerald-950/40',
              )}
            >
              {matches === false || !healthy ? (
                <ShieldAlert className="h-8 w-8 shrink-0 text-red-600" />
              ) : (
                <ShieldCheck className="h-8 w-8 shrink-0 text-emerald-600" />
              )}
              <div>
                <p className={cn('text-lg font-semibold', matches === false || !healthy ? 'text-red-800 dark:text-red-200' : 'text-emerald-900 dark:text-emerald-100')}>
                  {!healthy
                    ? 'This record has been tampered with'
                    : matches === false
                      ? 'This file does not match the receipt'
                      : matches
                        ? 'Verified: this exact file was submitted'
                        : 'Receipt found'}
                </p>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                  {matches === false
                    ? 'The file you chose is different from the one that was submitted, even if it looks the same.'
                    : `Submitted ${formatDateTime(result.receivedAt, true)} IST, by ${cloudName()} server time.`}
                  {matches === null && healthy ? ' Add the file above to check it is unchanged.' : ''}
                </p>
              </div>
            </div>
            <dl className="grid gap-x-6 gap-y-3 px-6 py-5 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-slate-500">Assignment</dt>
                <dd className="font-medium">{result.assignmentTitle}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Student</dt>
                <dd className="font-medium">{result.student}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Class</dt>
                <dd className="font-medium">{result.className}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Ledger</dt>
                <dd className="flex items-center gap-1.5 font-medium">
                  <Link2 className="h-3.5 w-3.5" /> Entry #{result.ledgerSeq} of {result.chain.length}
                  {result.chain.intact ? (
                    <span className="inline-flex items-center gap-1 text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" /> chain intact</span>
                  ) : (
                    <span className="text-red-600">chain broken</span>
                  )}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="flex items-center gap-1 text-xs text-slate-500"><Fingerprint className="h-3 w-3" /> Recorded SHA-256</dt>
                <dd className="break-all font-mono text-xs">{result.fileSha256}</dd>
              </div>
              {fileHash ? (
                <div className="sm:col-span-2">
                  <dt className="text-xs text-slate-500">Your file's SHA-256</dt>
                  <dd className={cn('break-all font-mono text-xs', matches ? 'text-emerald-700' : 'text-red-600')}>{fileHash}</dd>
                </div>
              ) : null}
            </dl>
          </Card>
        ) : null}
      </div>
    </div>
  )
}
