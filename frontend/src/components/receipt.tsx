import { Check, Copy, Download, ExternalLink, Fingerprint, ShieldCheck } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { useState } from 'react'
import { toast } from 'sonner'
import { cloudName } from '../lib/config'
import { formatBytes, formatDateTime, pagesLabel, shortHash } from '../lib/format'
import type { Version } from '../lib/types'
import { Button, Card, Modal } from './ui'

export function verifyLink(receiptId: string) {
  return `${window.location.origin}/verify?r=${encodeURIComponent(receiptId)}`
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      onClick={async () => {
        await navigator.clipboard.writeText(text)
        setCopied(true)
        toast.success(`${label} copied`)
        setTimeout(() => setCopied(false), 1500)
      }}
      className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
      aria-label={`Copy ${label}`}
    >
      {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
    </button>
  )
}

/** Compact receipt shown under the upload area once a file is recorded. */
export function ReceiptCard({ version, onOpen }: { version: Version; onOpen(): void }) {
  return (
    <Card className="border-emerald-200 bg-emerald-50/60 p-4 dark:border-emerald-900 dark:bg-emerald-950/40">
      <div className="flex items-center gap-3">
        <ShieldCheck className="h-6 w-6 shrink-0 text-emerald-600" />
        <p className="flex-1 text-sm font-semibold text-emerald-900 dark:text-emerald-200">Submission recorded</p>
        <Button variant="secondary" size="sm" onClick={onOpen}>
          Receipt
        </Button>
      </div>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs text-emerald-900/80 dark:text-emerald-200/80">
        <dt>Receipt ID</dt>
        <dd className="text-right font-mono font-medium">{version.receiptId}</dd>
        <dt>Received</dt>
        <dd className="text-right">{formatDateTime(version.receivedAt, true)} IST</dd>
        {version.ledgerSeq ? (
          <>
            <dt>Ledger entry</dt>
            <dd className="text-right">#{version.ledgerSeq}</dd>
          </>
        ) : null}
        <dt>SHA-256</dt>
        <dd className="text-right font-mono">{shortHash(version.sha256)}</dd>
      </dl>
    </Card>
  )
}

export function ReceiptDialog({
  version,
  title,
  open,
  onOpenChange,
}: {
  version: Version | null
  title: string
  open: boolean
  onOpenChange(o: boolean): void
}) {
  if (!version) return null
  const link = verifyLink(version.receiptId)

  const downloadTxt = () => {
    const text = [
      'CloudStream submission receipt',
      '',
      `Assignment:   ${title}`,
      `Receipt ID:   ${version.receiptId}`,
      `Received at:  ${formatDateTime(version.receivedAt, true)} IST (server time)`,
      `Version:      v${version.version}`,
      `Ledger entry: #${version.ledgerSeq ?? ''}`,
      `File size:    ${formatBytes(version.sizeBytes)}`,
      `SHA-256:      ${version.sha256 ?? ''}`,
      '',
      `Verify: ${link}`,
    ].join('\n')
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }))
    const a = Object.assign(document.createElement('a'), { href: url, download: `${version.receiptId}.txt` })
    a.click()
    URL.revokeObjectURL(url)
  }

  const rows: [string, React.ReactNode, string?][] = [
    ['Receipt ID', <span key="rid" className="font-mono">{version.receiptId}</span>, version.receiptId],
    ['Received', `${formatDateTime(version.receivedAt, true)} IST`],
    ['Version', `v${version.version}`],
    ['Ledger entry', version.ledgerSeq ? `#${version.ledgerSeq}` : 'Pending'],
    ['File', `${pagesLabel(version.pages)} · ${formatBytes(version.sizeBytes)}`],
  ]

  return (
    <Modal open={open} onOpenChange={onOpenChange} title="Submission receipt" description={title}>
      <div className="flex flex-col gap-5 sm:flex-row">
        <dl className="min-w-0 flex-1 space-y-2.5 text-sm">
          {rows.map(([k, v, copy]) => (
            <div key={k} className="flex items-center justify-between gap-3">
              <dt className="text-slate-500">{k}</dt>
              <dd className="flex items-center gap-1 text-right font-medium">
                {v}
                {copy ? <CopyButton text={copy} label={k} /> : null}
              </dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-col items-center gap-1.5 self-center rounded-lg border border-slate-200 p-3 dark:border-slate-800">
          <QRCodeSVG value={link} size={108} />
          <span className="text-[11px] text-slate-500">Scan to verify</span>
        </div>
      </div>
      <div className="mt-5 rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
        <p className="flex items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-slate-300">
          <Fingerprint className="h-3.5 w-3.5" /> SHA-256 fingerprint of your file
          <CopyButton text={version.sha256 ?? ''} label="Hash" />
        </p>
        <p className="mt-1 break-all font-mono text-[11px] leading-relaxed text-slate-500">{version.sha256}</p>
      </div>
      <p className="mt-4 text-xs text-slate-500">
        The time comes from {cloudName()}, not your device. This record is chained into the class ledger and the file is stored write-once,
        so neither you nor the teacher can change it later.
      </p>
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <Button variant="secondary" icon={<Download className="h-4 w-4" />} onClick={downloadTxt}>
          Download
        </Button>
        <Button icon={<ExternalLink className="h-4 w-4" />} onClick={() => window.open(link, '_blank')}>
          Open verify page
        </Button>
      </div>
    </Modal>
  )
}
