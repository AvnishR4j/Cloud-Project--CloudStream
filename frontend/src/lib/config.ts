export interface AppConfig {
  mock: boolean
  /** Which backend is behind apiUrl: AWS (Cognito sign-in) or Azure (CloudStream's own sign-in). */
  provider: 'aws' | 'azure'
  apiUrl: string
  region: string
  userPoolId: string
  userPoolClientId: string
}

let current: AppConfig | null = null

/** Runtime config: one build works for any deployed stack (scripts/write_frontend_config.py writes it). */
export async function loadConfig(): Promise<AppConfig> {
  const res = await fetch('/config.json', { cache: 'no-store' })
  const raw = (await res.json()) as Partial<AppConfig>
  const forceMock = new URLSearchParams(window.location.search).get('mock') === '1'
  current = {
    mock: forceMock || Boolean(raw.mock) || !raw.apiUrl,
    provider: raw.provider === 'azure' ? 'azure' : 'aws',
    apiUrl: (raw.apiUrl ?? '').replace(/\/$/, ''),
    region: raw.region ?? 'ap-south-1',
    userPoolId: raw.userPoolId ?? '',
    userPoolClientId: raw.userPoolClientId ?? '',
  }
  return current
}

export function config(): AppConfig {
  if (!current) throw new Error('Config not loaded')
  return current
}

/** "Azure" or "AWS", for the sentences that say whose clock stamped a submission. */
export function cloudName(): string {
  return current?.provider === 'azure' ? 'Azure' : 'AWS'
}
