let csrf: { token: string; headerName: string } | null = null
let csrfRequest: Promise<void> | null = null

export class ApiError extends Error {
  constructor(message: string, public status: number, public code?: string) {
    super(message)
  }
}

async function responseError(response: Response) {
  const body = await response.json().catch(() => null)
  return new ApiError(
    typeof body?.message === 'string' ? body.message : `请求未完成（${response.status}），请稍后重试`,
    response.status,
    typeof body?.code === 'string' ? body.code : undefined,
  )
}

async function call<T>(
  path: string, options: RequestInit, read: (response: Response) => Promise<T>, limit = 15000,
): Promise<T> {
  const controller = new AbortController()
  const abort = () => controller.abort()
  if (options.signal?.aborted) abort()
  else options.signal?.addEventListener('abort', abort, { once: true })
  let expired = false
  const timer = window.setTimeout(() => { expired = true; controller.abort() }, limit)

  try {
    const response = await fetch(`/api/v1${path}`, {
      ...options, signal: controller.signal, credentials: 'same-origin',
    })
    if (!response.ok) {
      if (response.status === 401 && !path.startsWith('/auth/')) {
        csrf = null
        window.dispatchEvent(new Event('campus-session-expired'))
      }
      throw await responseError(response)
    }
    return await read(response)
  } catch (error) {
    if (expired) {
      const write = options.method && options.method !== 'GET'
      throw new ApiError(write ? '请求超时，请先刷新核对处理结果，再决定是否重试。' : '请求超时，请稍后重试。', 0)
    }
    if (error instanceof TypeError) throw new ApiError('暂时无法连接教务服务，请检查网络后重试。', 0)
    if (error instanceof SyntaxError) throw new ApiError('服务返回了无法识别的响应，请刷新后重试。', 0)
    throw error
  } finally {
    window.clearTimeout(timer)
    options.signal?.removeEventListener('abort', abort)
  }
}

export function refreshCsrf() {
  if (!csrfRequest) {
    csrfRequest = call<{ token: string; headerName: string }>('/auth/csrf', {}, response => response.json())
      .then(data => { csrf = data })
      .finally(() => { csrfRequest = null })
  }
  return csrfRequest
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers = new Headers(options.headers)
  if (method !== 'GET') {
    if (!csrf) await refreshCsrf()
    if (csrf) headers.set(csrf.headerName, csrf.token)
  }
  if (typeof options.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  try {
    return await call(path, { ...options, method, headers }, async response =>
      response.status === 204 ? undefined as T : await response.json() as T,
    )
  } catch (error) {
    if (error instanceof ApiError && error.status === 403 && error.message.startsWith('安全令牌已失效')) {
      csrf = null
      throw new ApiError('安全令牌已失效，请再次操作。', 403, error.code)
    }
    throw error
  }
}

export async function downloadReport(path: string, filename: string) {
  const blob = await call(path, {}, async response => {
    const type = response.headers.get('Content-Type')?.toLowerCase() ?? ''
    if (!type.includes('spreadsheetml') && !type.startsWith('text/csv')) {
      throw new ApiError('未收到报表文件，请重新查询后导出。', 0)
    }
    return response.blob()
  }, 45000)
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 30000)
}

export async function login(username: string, password: string) {
  await refreshCsrf()
  await request('/auth/login', {
    method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ username, password }),
  })
  csrf = null
}

export async function logout() {
  await request('/auth/logout', { method: 'POST' })
  csrf = null
}
