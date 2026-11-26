import {
  confirmSignUp as amplifyConfirm,
  getCurrentUser,
  resendSignUpCode,
  signIn as amplifySignIn,
  signOut as amplifySignOut,
  signUp as amplifySignUp,
} from 'aws-amplify/auth'
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, ApiError } from './api'
import { config } from './config'
import { getToken, setToken } from './session'
import { setMockRole } from './mock'
import type { Me, Role } from './types'

type SignInResult = 'done' | 'confirm'

interface AuthState {
  me: Me | null
  loading: boolean
  demo: boolean
  signIn(email: string, password: string): Promise<SignInResult>
  signUp(name: string, email: string, password: string): Promise<SignInResult>
  confirm(email: string, code: string, password: string): Promise<void>
  resend(email: string): Promise<void>
  signInDemo(role: Role): Promise<void>
  signOut(): Promise<void>
  refresh(): Promise<void>
}

/** Azure backend: POST to CloudStream's own auth routes. Returns the response data. */
async function ownAuth(path: string, body: Record<string, string>): Promise<{ token?: string; verify?: boolean }> {
  let res: Response
  try {
    res = await fetch(`${config().apiUrl}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network', "Can't reach CloudStream. Check your internet connection.")
  }
  const json = await res.json().catch(() => ({}))
  if (!res.ok || json.error) {
    const err = json.error ?? {}
    throw new ApiError(res.status, err.code ?? 'http', err.message ?? `Request failed (${res.status}).`)
  }
  return json.data
}

const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const demo = config().mock
  const azure = config().provider === 'azure'
  const qc = useQueryClient()
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)

  const refresh = useCallback(async () => {
    setMe(await api().me())
  }, [])

  useEffect(() => {
    if (demo) {
      setLoading(false)
      return
    }
    const hasSession = azure ? Promise.resolve(getToken() ? true : Promise.reject(new Error('signed out'))) : getCurrentUser()
    hasSession
      .then(() => refresh())
      .catch(() => setMe(null))
      .finally(() => setLoading(false))
  }, [demo, azure, refresh])

  const value = useMemo<AuthState>(
    () => ({
      me,
      loading,
      demo,
      async signIn(email, password) {
        if (azure) {
          try {
            setToken((await ownAuth('/auth/login', { email: email.trim(), password })).token ?? null)
          } catch (e) {
            // Account exists but its email isn't confirmed yet: show the code box.
            if (e instanceof ApiError && e.code === 'email_unverified') return 'confirm'
            throw e
          }
          await refresh()
          return 'done'
        }
        const res = await amplifySignIn({ username: email.trim(), password })
        if (res.nextStep.signInStep === 'CONFIRM_SIGN_UP') return 'confirm'
        await refresh()
        return 'done'
      },
      async signUp(name, email, password) {
        if (azure) {
          // With email verification on, the server sends a code and returns no token yet.
          const out = await ownAuth('/auth/signup', { name: name.trim(), email: email.trim(), password })
          if (out.token) {
            setToken(out.token)
            await refresh()
            return 'done'
          }
          return 'confirm'
        }
        await amplifySignUp({
          username: email.trim(),
          password,
          options: { userAttributes: { email: email.trim(), name: name.trim() } },
        })
        return 'confirm'
      },
      async confirm(email, code, password) {
        if (azure) {
          const out = await ownAuth('/auth/verify', { email: email.trim(), code: code.trim() })
          setToken(out.token ?? null)
          await refresh()
          return
        }
        await amplifyConfirm({ username: email.trim(), confirmationCode: code.trim() })
        await amplifySignIn({ username: email.trim(), password })
        await refresh()
      },
      async resend(email) {
        if (azure) {
          await ownAuth('/auth/resend', { email: email.trim() })
          return
        }
        await resendSignUpCode({ username: email.trim() })
      },
      async signInDemo(role) {
        qc.clear()
        setMockRole(role)
        await refresh()
      },
      async signOut() {
        if (azure) setToken(null)
        else if (!demo) await amplifySignOut()
        qc.clear() // cached data belongs to the previous user
        setMe(null)
      },
      refresh,
    }),
    [me, loading, demo, azure, refresh, qc],
  )

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useAuth outside AuthProvider')
  return ctx
}
