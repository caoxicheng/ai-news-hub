import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Bell,
  Bookmark,
  ChevronRight,
  Clock3,
  Settings as Gear,
  UserRound,
  Camera,
  KeyRound,
  Trash2,
  Eye,
  EyeOff,
} from 'lucide-react'
import { Dialog, Switch } from 'antd-mobile'
import { api, cache, login, logout, me, signedOut, useSession } from './api'
import { notify, PageHead, Status } from './shared'
import type { Profile, Settings } from './types'

function Password({
  label,
  name,
  newPass = false,
}: {
  label: string
  name: string
  newPass?: boolean
}) {
  const [shown, show] = useState(false)
  return (
    <label>
      {label}
      <div className="field">
        <input
          required
          type={shown ? 'text' : 'password'}
          name={name}
          minLength={newPass ? 15 : 1}
          maxLength={128}
          placeholder={newPass ? '15～128 个字符' : '请输入密码'}
          autoComplete={newPass ? 'new-password' : 'current-password'}
        />
        <button
          type="button"
          aria-label={shown ? '隐藏密码' : '显示密码'}
          onClick={() => show(!shown)}
        >
          {shown ? <EyeOff size={19} /> : <Eye size={19} />}
        </button>
      </div>
    </label>
  )
}
export function Credentials({ mode }: { mode: 'login' | 'register' | 'password' }) {
  const nav = useNavigate()
  const { state } = useLocation()
  const changing = mode === 'password',
    register = mode === 'register'
  const title = changing ? '修改密码' : register ? '注册' : '登录'
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    const values = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
    const { username, password, confirm, old_password } = values
    if (mode !== 'login' && confirm !== password) {
      setError('两次输入的密码不一致')
      return
    }
    setError('')
    setBusy(true)
    try {
      if (changing) {
        await api(me + '/password', {
          method: 'PUT',
          data: { old_password, new_password: password },
        })
        signedOut()
        notify('密码已修改，请重新登录')
        nav('/login', { replace: true })
      } else if (register) {
        await api('/auth/register', { method: 'POST', data: { username, password } })
        notify('注册成功，请登录')
        nav('/login', { replace: true, state: { ...state, username } })
      } else {
        await login(username, password)
        const dest =
          typeof state?.from === 'string' && /^\/(?!\/)/.test(state.from) ? state.from : '/me'
        nav(dest, { replace: true, state: { save: state?.save } })
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="panel formPanel">
      <PageHead title={title} />
      <form className="fields" onSubmit={submit}>
        {!changing && (
          <>
            <img width="52" src="/mark.svg" alt="" />
            <h1>{register ? '创建账号' : '欢迎回来'}</h1>
            <label>
              用户名
              <input
                required
                pattern="[A-Za-z0-9_]{4,20}"
                name="username"
                placeholder="4～20 位字母、数字或下划线"
                defaultValue={state?.username}
                autoComplete="username"
              />
            </label>
          </>
        )}
        {changing && <Password label="原密码" name="old_password" />}
        <Password label={changing ? '新密码' : '密码'} name="password" newPass={mode !== 'login'} />
        {mode !== 'login' && <Password label="确认密码" name="confirm" newPass />}
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy}>
          {busy ? '提交中…' : title}
        </button>
        {!changing && (
          <Link className="link" replace to={register ? '/login' : '/register'} state={state}>
            {register ? '已有账号，去登录' : '没有账号？立即注册'}
          </Link>
        )}
      </form>
    </section>
  )
}
export function usePersonal<T>(path: string) {
  const uid = useSession((s) => s.uid)
  return useQuery({
    queryKey: ['private', uid, path],
    queryFn: ({ signal }) => api<T>(path, { signal }),
    enabled: !!uid,
    staleTime: 0,
  })
}
function Avatar({ data }: { data?: Profile }) {
  return data?.avatar ? (
    <img className="avatar" src={data.avatar} alt="头像" />
  ) : (
    <span className="avatar">
      <UserRound size={32} />
    </span>
  )
}
function Row({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link className="row" to={to}>
      {children}
      <ChevronRight size={18} />
    </Link>
  )
}
export function Mine() {
  const profile = usePersonal<Profile>(me)
  const count = usePersonal<{ count: number }>(me + '/favorites/count')
  const unread = usePersonal<{ count: number }>(me + '/notifications/unread-count')
  const n = unread.data?.count || 0
  const user = profile.data
  return (
    <section className="panel">
      {profile.isError ? (
        <Status error={profile.error} retry={() => profile.refetch()} />
      ) : (
        <Link className="profile" to={user ? '/profile' : '/login'}>
          <Avatar data={user} />
          <div>
            <h1>{user?.nickname || '登录 / 注册'}</h1>
            <p>{user ? '@' + user.username : '登录后同步收藏与浏览历史'}</p>
          </div>
          <ChevronRight />
        </Link>
      )}
      <Row to="/favorites">
        <Bookmark />
        我的收藏<small>{count.data?.count}</small>
      </Row>
      <Row to="/history">
        <Clock3 />
        浏览历史
      </Row>
      <Row to="/notifications">
        <Bell />
        消息通知{!!n && <b className="badge">{n > 99 ? '99+' : n}</b>}
      </Row>
      <Row to="/settings">
        <Gear />
        设置
      </Row>
    </section>
  )
}
export function ProfileEditor() {
  const profile = usePersonal<Profile>(me)
  const [busy, setBusy] = useState(false)
  const user = profile.data
  async function save(file?: File, nickname?: string) {
    if (busy) return
    if (file && file.size > 5 * 1024 * 1024) {
      notify('头像不能超过 5 MiB')
      return
    }
    const form = new FormData()
    if (file) form.append('file', file)
    setBusy(true)
    try {
      if (file) await api(me + '/avatar', { method: 'PUT', data: form })
      else await api(me, { method: 'PATCH', data: { nickname } })
      notify('资料已更新')
    } catch (e) {
      notify(e)
    } finally {
      await profile.refetch()
      setBusy(false)
    }
  }
  return (
    <section className="panel">
      <PageHead title="编辑资料" />
      {!user ? (
        <Status
          error={profile.error}
          retry={profile.isError ? () => profile.refetch() : undefined}
        />
      ) : (
        <form
          className="fields"
          onSubmit={(e) => {
            e.preventDefault()
            void save(undefined, String(new FormData(e.currentTarget).get('nickname')).trim())
          }}
        >
          <label className="upload">
            <Avatar data={user} />
            <Camera size={18} />
            更换头像
            <input
              hidden
              disabled={busy}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void save(f)
                e.target.value = ''
              }}
            />
          </label>
          <label>
            用户名
            <input disabled value={user.username} />
          </label>
          <label>
            昵称
            <input required name="nickname" maxLength={30} defaultValue={user.nickname} />
          </label>
          <button className="primary" disabled={busy}>
            保存昵称
          </button>
        </form>
      )}
    </section>
  )
}
export async function clearHistory() {
  if (
    await Dialog.confirm({
      title: '清空浏览历史？',
      content: '全部浏览记录将被删除，此操作无法撤销。',
      confirmText: '清空',
    })
  ) {
    try {
      await api(me + '/history', { method: 'DELETE' })
      notify('已清空')
    } catch (e) {
      notify(e)
    }
    await cache.resetQueries({ queryKey: ['private', useSession.getState().uid, me + '/history'] })
  }
}
export function Preferences() {
  const nav = useNavigate()
  const path = me + '/settings'
  const q = usePersonal<Settings>(path)
  const uid = useSession((s) => s.uid)
  const [busy, setBusy] = useState(false)
  async function change(field: keyof Settings, value: boolean) {
    if (busy) return
    setBusy(true)
    try {
      const data = await api<Settings>(path, { method: 'PATCH', data: { [field]: value } })
      if (uid === useSession.getState().uid) cache.setQueryData(['private', uid, path], data)
    } catch (e) {
      notify(e)
      if (uid === useSession.getState().uid) await q.refetch()
    } finally {
      setBusy(false)
    }
  }
  async function leave() {
    if (!(await Dialog.confirm({ title: '退出当前账号？', confirmText: '退出' }))) return
    try {
      await logout()
      nav('/', { replace: true })
    } catch (e) {
      notify(e)
    }
  }
  return (
    <section className="panel">
      <PageHead title="设置" />
      {!q.data ? (
        <Status error={q.error} retry={q.isError ? () => q.refetch() : undefined} />
      ) : (
        (['notification_enabled', 'history_enabled'] as const).map((key) => (
          <div key={key} className="row">
            <div>
              {key === 'history_enabled' ? '记录浏览历史' : '接收普通通知'}
              <p>{key === 'history_enabled' ? '关闭后保留已有记录' : '账号安全提醒始终开启'}</p>
            </div>
            <Switch disabled={busy} checked={q.data![key]} onChange={(v) => change(key, v)} />
          </div>
        ))
      )}
      <Row to="/password">
        <KeyRound />
        修改密码
      </Row>
      <button className="row" onClick={clearHistory}>
        <Trash2 />
        清空浏览历史
      </button>
      <button className="row danger" onClick={leave}>
        退出登录
      </button>
    </section>
  )
}
