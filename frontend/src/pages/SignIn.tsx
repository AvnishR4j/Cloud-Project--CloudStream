import { BrainCircuit, GraduationCap, Send, ShieldCheck, UserRound } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Logo } from '../components/AppShell'
import { Button, Card, ErrorNote, Field, Input } from '../components/ui'
import { errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { cloudName } from '../lib/config'
import { mockUsers } from '../lib/mock'

const PILLARS = [
  { icon: ShieldCheck, title: 'Deadlines you can prove', body: 'Server timestamps, a hash-chained ledger and write-once storage. Every file gets a verifiable receipt.' },
  { icon: Send, title: 'Submit from anywhere', body: 'Upload on the web or send the PDF to a Telegram bot. Reminders arrive before deadlines.' },
  { icon: BrainCircuit, title: 'Insight for teachers', body: 'AI-drafted feedback and class-wide patterns, always approved by the teacher.' },
]

type Mode = 'signin' | 'signup' | 'confirm'

export default function SignIn() {
  const { demo, signIn, signUp, confirm, resend, signInDemo } = useAuth()
  const navigate = useNavigate()
  const [mode, setMode] = useState<Mode>('signin')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await fn()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (mode === 'signin')
      run(async () => {
        if ((await signIn(email, password)) === 'confirm') setMode('confirm')
        else navigate('/')
      })
    if (mode === 'signup')
      run(async () => {
        if ((await signUp(name, email, password)) === 'confirm') setMode('confirm')
        else navigate('/')
      })
    if (mode === 'confirm')
      run(async () => {
        await confirm(email, code, password)
        navigate('/')
      })
  }

  const users = mockUsers()

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden overflow-hidden bg-slate-950 px-12 py-12 text-white lg:flex lg:flex-col">
        <div className="pointer-events-none absolute -left-32 -top-32 h-96 w-96 rounded-full bg-brand-600/30 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-40 right-0 h-96 w-96 rounded-full bg-sky-500/20 blur-3xl" />
        <Logo className="relative text-lg text-white" />
        <div className="relative mt-auto max-w-lg">
          <h1 className="text-4xl font-semibold leading-tight tracking-tight">
            Assignment submissions
            <br />
            <span className="text-brand-300">you can prove.</span>
          </h1>
          <p className="mt-4 text-base text-slate-300">
            One place to post work, collect PDFs and track every deadline, built on {cloudName()} serverless.
          </p>
          <ul className="mt-10 space-y-6">
            {PILLARS.map(({ icon: Icon, title, body }) => (
              <li key={title} className="flex gap-4">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-white/10 ring-1 ring-white/15">
                  <Icon className="h-5 w-5 text-brand-200" />
                </span>
                <div>
                  <p className="font-medium">{title}</p>
                  <p className="mt-0.5 text-sm text-slate-400">{body}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative mt-auto pt-12 text-xs text-slate-500">UCS531 Cloud Computing · Team Upstream · Thapar Institute</p>
      </section>

      <section className="flex items-center justify-center px-4 py-12 sm:px-8">
        <div className="w-full max-w-sm">
          <Logo className="mb-8 text-lg lg:hidden" />
          {demo ? (
            <>
              <h2 className="text-2xl font-semibold tracking-tight">Try CloudStream</h2>
              <p className="mt-1 text-sm text-slate-500">Demo mode with a sample class of 24 students. Nothing is saved.</p>
              <div className="mt-8 space-y-3">
                {([
                  ['teacher', GraduationCap, `Continue as teacher`, users.teacher.name],
                  ['student', UserRound, `Continue as student`, users.student.name],
                ] as const).map(([role, Icon, label, who]) => (
                  <button
                    key={role}
                    onClick={() => run(async () => { await signInDemo(role); navigate('/') })}
                    className="group flex w-full items-center gap-4 rounded-xl border border-slate-200 bg-white p-4 text-left transition hover:border-brand-300 hover:shadow-sm dark:border-slate-800 dark:bg-slate-900"
                  >
                    <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-50 text-brand-600 group-hover:bg-brand-600 group-hover:text-white dark:bg-brand-500/10">
                      <Icon className="h-5 w-5" />
                    </span>
                    <span>
                      <span className="block text-sm font-semibold">{label}</span>
                      <span className="block text-xs text-slate-500">{who}</span>
                    </span>
                  </button>
                ))}
              </div>
            </>
          ) : (
            <>
              <h2 className="text-2xl font-semibold tracking-tight">
                {mode === 'signin' ? 'Sign in' : mode === 'signup' ? 'Create your account' : 'Check your email'}
              </h2>
              <p className="mt-1 text-sm text-slate-500">
                {mode === 'signin' && 'Welcome back. Use your college email.'}
                {mode === 'signup' && 'Students sign up here. Teachers get an account from the admin.'}
                {mode === 'confirm' && `We sent a 6-digit code to ${email}.`}
              </p>
              <Card className="mt-6 p-6">
                <form onSubmit={onSubmit} className="space-y-4">
                  {mode === 'signup' ? (
                    <Field label="Full name" htmlFor="name">
                      <Input id="name" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" required />
                    </Field>
                  ) : null}
                  {mode !== 'confirm' ? (
                    <>
                      <Field label="Email" htmlFor="email">
                        <Input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required />
                      </Field>
                      <Field label="Password" htmlFor="password" hint={mode === 'signup' ? 'At least 8 characters, with a number.' : undefined}>
                        <Input
                          id="password"
                          type="password"
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                          autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                          required
                          minLength={8}
                        />
                      </Field>
                    </>
                  ) : (
                    <Field label="Verification code" htmlFor="code">
                      <Input id="code" inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" required />
                    </Field>
                  )}
                  {error ? <ErrorNote>{error}</ErrorNote> : null}
                  <Button type="submit" className="w-full" loading={busy}>
                    {mode === 'signin' ? 'Sign in' : mode === 'signup' ? 'Create account' : 'Verify and continue'}
                  </Button>
                </form>
              </Card>
              <p className="mt-4 text-center text-sm text-slate-500">
                {mode === 'signin' ? (
                  <>
                    New here?{' '}
                    <button className="font-medium text-brand-600 hover:underline" onClick={() => setMode('signup')}>
                      Create an account
                    </button>
                  </>
                ) : mode === 'signup' ? (
                  <>
                    Already registered?{' '}
                    <button className="font-medium text-brand-600 hover:underline" onClick={() => setMode('signin')}>
                      Sign in
                    </button>
                  </>
                ) : (
                  <button className="font-medium text-brand-600 hover:underline" onClick={() => run(() => resend(email))}>
                    Send a new code
                  </button>
                )}
              </p>
            </>
          )}
          {error && demo ? <div className="mt-4"><ErrorNote>{error}</ErrorNote></div> : null}
          <p className="mt-10 text-center text-xs text-slate-500">
            Have a receipt?{' '}
            <Link to="/verify" className="font-medium text-brand-600 hover:underline">
              Verify a submission
            </Link>
          </p>
        </div>
      </section>
    </div>
  )
}
