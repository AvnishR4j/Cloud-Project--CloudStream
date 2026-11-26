import { FileUp, FileText } from 'lucide-react'
import { useRef, useState, type DragEvent } from 'react'
import { formatBytes } from '../lib/format'
import { cn } from './ui'

const MAX = 10 * 1024 * 1024

export function Dropzone({
  onFile,
  disabled,
  progress,
  fileName,
  compact,
}: {
  onFile(file: File): void
  disabled?: boolean
  progress?: number | null
  fileName?: string
  compact?: boolean
}) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [error, setError] = useState('')

  const accept = (file?: File | null) => {
    if (!file) return
    setError('')
    const looksPdf = file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')
    if (!looksPdf) return setError('Please choose a PDF file.')
    if (file.size > MAX) return setError(`This file is ${formatBytes(file.size)}. The limit is 10 MB.`)
    if (file.size < 1024) return setError('This file looks empty.')
    onFile(file)
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    if (!disabled) accept(e.dataTransfer.files?.[0])
  }

  if (progress !== null && progress !== undefined) {
    return (
      <div className="rounded-xl border border-slate-200 p-5 dark:border-slate-800">
        <div className="flex items-center gap-3">
          <FileText className="h-8 w-8 shrink-0 text-brand-600" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{fileName}</p>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
              <div className="h-full rounded-full bg-brand-600 transition-all" style={{ width: `${Math.round(progress * 100)}%` }} />
            </div>
          </div>
          <span className="w-10 text-right text-sm tabular-nums text-slate-500">{Math.round(progress * 100)}%</span>
        </div>
      </div>
    )
  }

  return (
    <div>
      <button
        type="button"
        disabled={disabled}
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        className={cn(
          'flex w-full flex-col items-center justify-center rounded-xl border-2 border-dashed text-center transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
          compact ? 'px-4 py-5' : 'px-6 py-10',
          over ? 'border-brand-500 bg-brand-50 dark:bg-brand-500/10' : 'border-slate-300 hover:border-brand-400 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800/50',
          disabled && 'cursor-not-allowed opacity-50',
        )}
      >
        <span className={cn('flex items-center justify-center rounded-full bg-brand-600 text-white shadow-sm', compact ? 'mb-2 h-9 w-9' : 'mb-3 h-11 w-11')}>
          <FileUp className={compact ? 'h-4 w-4' : 'h-5 w-5'} />
        </span>
        <span className="text-sm font-semibold">{compact ? 'Replace file' : 'Submit PDF'}</span>
        <span className="mt-1 text-xs text-slate-500">Drag a file here or click to choose · PDF, up to 10 MB</span>
      </button>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
        className="hidden"
        onChange={(e) => {
          accept(e.target.files?.[0])
          e.target.value = ''
        }}
      />
      {error ? <p className="mt-2 text-xs text-red-600">{error}</p> : null}
    </div>
  )
}
