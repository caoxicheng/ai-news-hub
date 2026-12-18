import axios, { type AxiosRequestConfig } from 'axios'
import { create } from 'zustand'
import { QueryClient } from '@tanstack/react-query'
import type { Token } from './types'

export const cache = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false, staleTime: 60000 },
    mutations: { retry: false },
  },
})
export const me = '/users/me'
const http = axios.create({
  baseURL: '/api/v1',
  timeout: 12000,
  withCredentials: true,
})
const csrf = { 'X-CSRF-Protection': '1' }
type Session = {
  status: 'loading' | 'guest' | 'active' | 'failed' | 'logoutFailed'
  uid?: string
  token?: string
}
export const useSession = create<Session>(() => ({ status: 'loading' }))
const current = useSession.getState
const tabs = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('ai-news-auth') : null
let epoch = 0
function reset(status: Session['status'], data?: Token) {
  epoch++
  useSession.setState({ status, uid: data?.user.id, token: data?.access_token }, true)
  cache.removeQueries({ queryKey: ['private'] })
}
async function locked<T>(fn: () => Promise<T>): Promise<T> {
  return navigator.locks ? navigator.locks.request('ai-news-auth', fn) : fn()
}
export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: number,
  ) {
    super(message)
  }
}
type Envelope<T> = { code: number; message: string; data: T }
async function send<T>(url: string, config: AxiosRequestConfig): Promise<T> {
  try {
    const { data } = await http.request<Envelope<T>>({ ...config, url })
    return data.data
  } catch (e) {
    if (!axios.isAxiosError(e)) throw e
    const body = e.response?.data
    const msg = body?.data?.errors?.[0]?.message || body?.message
    throw new ApiError(
      msg || (e.code === 'ECONNABORTED' ? '请求超时，请核对操作结果' : '连接失败，请稍后重试'),
      body?.code ?? 0,
    )
  }
}
let pending: Promise<void> | undefined
export function restore() {
  if (pending) return pending
  const version = epoch
  pending = locked(async () => {
    if (epoch !== version) return
    try {
      const data = await send<Token>('/auth/refresh', {
        method: 'POST',
        headers: csrf,
      })
      if (epoch !== version) return
      if (current().uid === data.user.id) useSession.setState({ token: data.access_token })
      else reset('active', data)
    } catch (e) {
      if (epoch !== version) return
      reset(e instanceof ApiError && [10003, 10005, 10007].includes(e.code) ? 'guest' : 'failed')
    }
  }).finally(() => {
    pending = undefined
  })
  return pending
}
export async function login(username: string, password: string) {
  await locked(async () => {
    const data = await send<Token>('/auth/login', {
      method: 'POST',
      headers: csrf,
      data: { username, password },
    })
    reset('active', data)
    tabs?.postMessage('login')
  })
}
export async function logout() {
  reset('loading')
  try {
    await locked(() => send('/auth/logout', { method: 'POST', headers: csrf }))
    signedOut()
  } catch (e) {
    reset('logoutFailed')
    throw e
  }
}
export function signedOut() {
  reset('guest')
  tabs?.postMessage('logout')
}
if (tabs)
  tabs.onmessage = ({ data }) => {
    if (data === 'logout') reset('guest')
    if (data === 'login') {
      reset('loading')
      void Promise.resolve(pending).then(() => {
        if (current().status === 'loading') return restore()
      })
    }
  }

// 只重发明确在认证阶段被拒绝的请求，轮换和登录不走重试分支。
export async function api<T>(url: string, config: AxiosRequestConfig = {}): Promise<T> {
  if (!/^\/(?:news|users|categories|auth)(?:\/|$)/.test(url)) throw new Error('请求路径无效')
  const auth = url.startsWith(me) || /^\/news\/\d+(\/views)?$/.test(url)
  const { token, uid } = current()
  const version = epoch
  const attempt = async (access?: string) => {
    const result = await send<T>(url, {
      ...config,
      headers: {
        ...(auth && access ? { Authorization: 'Bearer ' + access } : {}),
        ...(url === me + '/password' ? csrf : {}),
      },
    })
    if (auth && version !== epoch) throw new ApiError('账号已切换，请重新操作', 10007)
    return result
  }
  try {
    return await attempt(token)
  } catch (error) {
    if (!auth || !token || !(error instanceof ApiError)) throw error
    if (error.code === 10002) {
      if (current().token === token) await restore()
      if (epoch === version && uid === current().uid && current().token)
        return attempt(current().token)
    }
    if ([10005, 10007, 10008].includes(error.code) && current().token === token) reset('guest')
    throw error
  }
}

export async function chatStream(payload: object, signal: AbortSignal) {
  const version = epoch
  const sendStream = (token?: string) =>
    fetch('/api/v1/users/me/chats/stream', {
      method: 'POST',
      credentials: 'same-origin',
      signal,
      headers: {
        Authorization: 'Bearer ' + token,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    })
  const { token } = current()
  let res = await sendStream(token)
  if (res.status === 401 && (await res.clone().json()).code === 10002) {
    if (current().token === token) await restore()
    if (version === epoch && current().token) res = await sendStream(current().token)
  }
  if (version !== epoch) throw new Error('登录状态已改变')
  if (!res.ok) {
    const err = await res.json().catch(() => null)
    if ([10005, 10007, 10008].includes(err?.code)) reset('guest')
    throw new Error(err?.message || '问答服务暂不可用')
  }
  if (!res.body) throw new Error('无法读取回答')
  return res.body.pipeThrough(new TextDecoderStream()).getReader()
}
