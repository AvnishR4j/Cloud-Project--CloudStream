import { useMutation } from '@tanstack/react-query'
import { CalendarPlus, Check, CheckCircle2, Copy, ExternalLink, Loader2, Send, Unlink } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { PageHeader } from '../../components/AppShell'
import { Avatar, Badge, Button, Card } from '../../components/ui'
import { api, errorMessage } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import type { TelegramLink } from '../../lib/types'

function TelegramCard() {
  const { me, refresh } = useAuth()
  const [link, setLink] = useState<TelegramLink | null>(null)
  const linked = Boolean(me?.telegramLinked)

  const start = useMutation({
    mutationFn: () => api().telegramLink(),
    onSuccess: setLink,
    onError: (err) => toast.error(errorMessage(err)),
  })
  const stop = useMutation({
    mutationFn: () => api().telegramUnlink(),
    onSuccess: async () => {
      await refresh()
      toast.success('Telegram disconnected')
    },
  })

  // While a link is open, check every 3 s whether the student has pressed Start in Telegram.
  useEffect(() => {
    if (!link || linked) return
    const id = setInterval(() => void refresh(), 3000)
    return () => clearInterval(id)
  }, [link, linked, refresh])

  useEffect(() => {
    if (linked && link) {
      setLink(null)
      toast.success('Telegram connected', { description: 'You can now submit by sending a PDF to the bot.' })
    }
  }, [linked, link])

  return (
    <Card className="p-6">
      <div className="flex items-start gap-4">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-sky-600 dark:bg-sky-500/10">
          <Send className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-semibold">Telegram</h2>
            {linked ? <Badge tone="green" icon={<CheckCircle2 className="h-3 w-3" />}>Connected</Badge> : null}
          </div>
          <p className="mt-1 text-sm text-slate-500">
            Submit by sending a PDF to the CloudStream bot, get your receipt in the chat, and get reminders before deadlines.
          </p>

          {!me?.telegramAvailable ? (
            <p className="mt-4 text-sm text-slate-500">Telegram isn't set up for this deployment yet.</p>
          ) : linked ? (
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <p className="text-sm">
                Send a PDF or type <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs dark:bg-slate-800">/pending</span> in the chat.
              </p>
              <Button variant="ghost" size="sm" icon={<Unlink className="h-3.5 w-3.5" />} loading={stop.isPending} onClick={() => stop.mutate()}>
                Disconnect
              </Button>
            </div>
          ) : link ? (
            <div className="mt-5 flex flex-col gap-5 sm:flex-row sm:items-center">
              <div className="self-start rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-700">
                <QRCodeSVG value={link.deepLink} size={128} />
              </div>
              <div className="space-y-3 text-sm">
                <p>
                  <span className="font-medium">On your phone:</span> scan the code, or tap the button, then press <b>Start</b>.
                </p>
                <Button icon={<ExternalLink className="h-4 w-4" />} onClick={() => window.open(link.deepLink, '_blank')}>
                  Open @{link.botUsername}
                </Button>
                <p className="flex items-center gap-2 text-xs text-slate-500">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> Waiting for you to press Start… (link valid 15 minutes)
                </p>
              </div>
            </div>
          ) : (
            <Button className="mt-4" icon={<Send className="h-4 w-4" />} loading={start.isPending} onClick={() => start.mutate()}>
              Connect Telegram
            </Button>
          )}
        </div>
      </div>
    </Card>
  )
}

function CalendarCard() {
  const { me } = useAuth()
  const [copied, setCopied] = useState(false)
  const url = me?.calendarUrl
  if (!url) return null
  const webcal = url.replace(/^https?:/, 'webcal:')
  const google = `https://calendar.google.com/calendar/r?cid=${encodeURIComponent(webcal)}`
  return (
    <Card className="p-6">
      <div className="flex items-start gap-4">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10">
          <CalendarPlus className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">Deadlines in your calendar</h2>
          <p className="mt-1 text-sm text-slate-500">Subscribe once. New assignments appear automatically, with an alert a day before.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button icon={<CalendarPlus className="h-4 w-4" />} onClick={() => window.open(google, '_blank')}>
              Add to Google Calendar
            </Button>
            <Button
              variant="secondary"
              icon={copied ? <Check className="h-4 w-4 text-emerald-600" /> : <Copy className="h-4 w-4" />}
              onClick={async () => {
                await navigator.clipboard.writeText(url)
                setCopied(true)
                toast.success('Calendar link copied', { description: 'Paste it into Outlook or Apple Calendar as a subscription.' })
                setTimeout(() => setCopied(false), 1500)
              }}
            >
              Copy link
            </Button>
          </div>
          <p className="mt-3 text-xs text-slate-500">This link is private to you. Don't share it.</p>
        </div>
      </div>
    </Card>
  )
}

export default function Profile() {
  const { me } = useAuth()
  if (!me) return null
  return (
    <>
      <PageHeader title="Profile" />
      <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
        <div className="space-y-6">
          <TelegramCard />
          <CalendarCard />
        </div>
        <Card className="h-fit p-6">
          <div className="flex items-center gap-3">
            <Avatar name={me.name} className="h-11 w-11 text-sm" />
            <div className="min-w-0">
              <p className="truncate font-semibold">{me.name}</p>
              <p className="truncate text-sm text-slate-500">{me.email}</p>
            </div>
          </div>
          <dl className="mt-5 space-y-2 text-sm">
            <div className="flex justify-between">
              <dt className="text-slate-500">Role</dt>
              <dd className="capitalize">{me.role}</dd>
            </div>
            {me.classes.map((c) => (
              <div key={c.classId} className="flex justify-between gap-3">
                <dt className="text-slate-500">Class</dt>
                <dd className="truncate text-right">{c.name}</dd>
              </div>
            ))}
          </dl>
        </Card>
      </div>
    </>
  )
}
