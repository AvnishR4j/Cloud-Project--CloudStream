/** Sign-in token for the Azure backend (the AWS build keeps its session inside Amplify instead). */
const KEY = 'cloudstream.token'

export function getToken(): string | null {
  try {
    return localStorage.getItem(KEY)
  } catch {
    return null
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(KEY, token)
    else localStorage.removeItem(KEY)
  } catch {
    /* private mode: the session simply won't survive a reload */
  }
}
