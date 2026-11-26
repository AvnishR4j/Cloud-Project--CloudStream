import * as Menu from '@radix-ui/react-dropdown-menu'
import { ChevronDown, LogOut, Moon, ShieldCheck, Sun, UserRound } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { Avatar, Badge, cn } from './ui'

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-2 font-semibold tracking-tight', className)}>
      <svg viewBox="0 0 32 32" className="h-7 w-7" aria-hidden>
        <rect width="32" height="32" rx="8" className="fill-brand-600" />
        <path d="M9 20c0-3 2.4-5.4 5.4-5.4.6-2.6 2.9-4.6 5.6-4.6 3.2 0 5.7 2.6 5.7 5.7 0 .3 0 .6-.1.9" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" />
        <path d="M8 24h16" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" />
      </svg>
      CloudStream
    </span>
  )
}

function useDarkMode(): [boolean, () => void] {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
  }, [dark])
  return [dark, () => setDark((d) => !d)]
}

export function AppShell({ children }: { children: ReactNode }) {
  const { me, signOut, demo } = useAuth()
  const [dark, toggleDark] = useDarkMode()
  const navigate = useNavigate()
  const home = me?.role === 'teacher' ? '/t' : '/s'
  const cls = me?.classes[0]

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/85 backdrop-blur dark:border-slate-800 dark:bg-slate-950/85">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-4 px-4 sm:px-6">
          <Link to={home} className="text-slate-900 dark:text-white">
            <Logo />
          </Link>
          {cls ? (
            <span className="hidden truncate border-l border-slate-200 pl-4 text-sm text-slate-500 md:inline dark:border-slate-800">
              {cls.name}
            </span>
          ) : null}
          <nav className="ml-2 hidden items-center gap-1 sm:flex">
            <NavLink
              to={home}
              end
              className={({ isActive }) =>
                cn('rounded-md px-3 py-1.5 text-sm font-medium', isActive ? 'bg-slate-100 text-slate-900 dark:bg-slate-800 dark:text-white' : 'text-slate-500 hover:text-slate-900 dark:hover:text-white')
              }
            >
              {me?.role === 'teacher' ? 'Assignments' : 'My work'}
            </NavLink>
            {me?.role === 'student' ? (
              <NavLink
                to="/s/profile"
                className={({ isActive }) =>
                  cn('rounded-md px-3 py-1.5 text-sm font-medium', isActive ? 'bg-slate-100 text-slate-900 dark:bg-slate-800 dark:text-white' : 'text-slate-500 hover:text-slate-900 dark:hover:text-white')
                }
              >
                Profile
              </NavLink>
            ) : null}
            <NavLink
              to="/verify"
              className={({ isActive }) =>
                cn('rounded-md px-3 py-1.5 text-sm font-medium', isActive ? 'bg-slate-100 text-slate-900 dark:bg-slate-800 dark:text-white' : 'text-slate-500 hover:text-slate-900 dark:hover:text-white')
              }
            >
              Verify a receipt
            </NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-2">
            {demo ? <Badge tone="amber">Demo data</Badge> : null}
            <button
              onClick={toggleDark}
              className="rounded-md p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800 dark:hover:text-white"
              aria-label="Toggle dark mode"
            >
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            {me ? (
              <Menu.Root>
                <Menu.Trigger className="flex items-center gap-2 rounded-lg py-1 pl-1 pr-2 hover:bg-slate-100 dark:hover:bg-slate-800">
                  <Avatar name={me.name} className="h-7 w-7" />
                  <span className="hidden text-sm font-medium sm:inline">{me.name.split(' ')[0]}</span>
                  <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
                </Menu.Trigger>
                <Menu.Portal>
                  <Menu.Content align="end" sideOffset={6} className="z-50 min-w-[220px] animate-slide-in rounded-lg border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-800 dark:bg-slate-900">
                    <div className="px-3 py-2">
                      <p className="text-sm font-medium">{me.name}</p>
                      <p className="text-xs text-slate-500">{me.email}</p>
                      <p className="mt-1 text-xs capitalize text-slate-500">{me.role}</p>
                    </div>
                    <Menu.Separator className="my-1 h-px bg-slate-100 dark:bg-slate-800" />
                    {me.role === 'student' ? (
                      <Menu.Item asChild>
                        <Link to="/s/profile" className="flex items-center gap-2 rounded-md px-3 py-2 text-sm outline-none data-[highlighted]:bg-slate-100 dark:data-[highlighted]:bg-slate-800">
                          <UserRound className="h-4 w-4" /> Profile, Telegram, calendar
                        </Link>
                      </Menu.Item>
                    ) : null}
                    <Menu.Item asChild>
                      <Link to="/verify" className="flex items-center gap-2 rounded-md px-3 py-2 text-sm outline-none data-[highlighted]:bg-slate-100 dark:data-[highlighted]:bg-slate-800">
                        <ShieldCheck className="h-4 w-4" /> Verify a receipt
                      </Link>
                    </Menu.Item>
                    <Menu.Item
                      onSelect={() => void signOut().then(() => navigate('/signin'))}
                      className="flex cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-sm text-red-600 outline-none data-[highlighted]:bg-red-50 dark:data-[highlighted]:bg-red-950"
                    >
                      <LogOut className="h-4 w-4" /> Sign out
                    </Menu.Item>
                  </Menu.Content>
                </Menu.Portal>
              </Menu.Root>
            ) : null}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">{children}</main>
    </div>
  )
}

export function PageHeader({ title, subtitle, actions, back }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; back?: ReactNode }) {
  return (
    <div className="mb-6">
      {back}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {subtitle ? <div className="mt-1 text-sm text-slate-500">{subtitle}</div> : null}
        </div>
        {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
      </div>
    </div>
  )
}
