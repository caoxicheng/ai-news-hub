import { createRoot } from 'react-dom/client'
import { lazy, Suspense, useLayoutEffect, type ReactNode } from 'react'
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { QueryClientProvider } from '@tanstack/react-query'
import { House, Bookmark, Flame, UserRound, Bell, Sparkles } from 'lucide-react'
import { cache, restore, useSession, logout, me } from './api'
import Feed, { Hot } from './Feed'
import { Credentials, Mine, ProfileEditor, Preferences, usePersonal } from './Account'
import { Inbox, Message, Library } from './Personal'
import { Status, notify } from './shared'
import './style.css'

const Chat = lazy(() => import('./Chat'))
const Article = lazy(() => import('./Article'))
const links = [
  ['/', '首页', House],
  ['/hot', '热点', Flame],
  ['/chat', '问答', Sparkles],
  ['/favorites', '收藏', Bookmark],
  ['/me', '我的', UserRound],
] as const
function Require({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const uid = useSession((s) => s.uid)
  return uid ? (
    children
  ) : (
    <div className="panel gate">
      <UserRound size={40} />
      <h2>登录后查看</h2>
      <Link className="primary" to="/login" state={{ from: pathname }} replace>
        去登录
      </Link>
      <Link className="link" to="/">
        返回首页
      </Link>
    </div>
  )
}
function App() {
  const { pathname } = useLocation()
  const { status, uid } = useSession()
  const unread = usePersonal<{ count: number }>(me + '/notifications/unread-count')
  const home = pathname === '/'
  useLayoutEffect(() => {
    if (!home) window.scrollTo(0, 0)
  }, [pathname, home])
  return (
    <>
      <header>
        <div className="bar">
          <Link className="brand" to="/">
            <img src="/mark.svg" alt="" />
            AI掘金头条
          </Link>
          <nav>
            {links.map(([to, name, Icon]) => (
              <NavLink end key={to} to={to}>
                <Icon size={21} />
                {name}
              </NavLink>
            ))}
          </nav>
          <Link className="bell" aria-label="消息通知" to="/notifications">
            <Bell size={21} />
            {!!unread.data?.count && <i />}
          </Link>
          <Link className="account" to={uid ? '/me' : '/login'}>
            {uid ? '个人中心' : '登录'}
          </Link>
        </div>
      </header>
      <main className={home ? 'home' : ''}>
        {status === 'loading' ? (
          <Status />
        ) : status === 'logoutFailed' ? (
          <Status retry={() => logout().catch(notify)}>退出尚未确认</Status>
        ) : status === 'failed' ? (
          <Status retry={() => restore()}>暂时无法恢复登录状态</Status>
        ) : (
          <Suspense fallback={<Status />}>
            <Routes>
              <Route path="/" element={<Feed />} />
              <Route
                path="/chat"
                element={
                  <Require>
                    <Chat key={uid} />
                  </Require>
                }
              />
              <Route path="/hot" element={<Hot />} />
              <Route path="/news/:id" element={<Article key={pathname} />} />
              <Route path="/me" element={<Mine />} />
              <Route path="/login" element={<Credentials key="login" mode="login" />} />
              <Route path="/register" element={<Credentials key="register" mode="register" />} />
              <Route
                path="/favorites"
                element={
                  <Require>
                    <Library />
                  </Require>
                }
              />
              <Route
                path="/history"
                element={
                  <Require>
                    <Library history />
                  </Require>
                }
              />
              <Route
                path="/notifications"
                element={
                  <Require>
                    <Inbox />
                  </Require>
                }
              />
              <Route
                path="/notifications/:id"
                element={
                  <Require>
                    <Message />
                  </Require>
                }
              />
              <Route
                path="/settings"
                element={
                  <Require>
                    <Preferences />
                  </Require>
                }
              />
              <Route
                path="/profile"
                element={
                  <Require>
                    <ProfileEditor />
                  </Require>
                }
              />
              <Route
                path="/password"
                element={
                  <Require>
                    <Credentials mode="password" />
                  </Require>
                }
              />
              <Route
                path="*"
                element={
                  <Status>
                    页面不存在，
                    <Link className="link" to="/">
                      返回首页
                    </Link>
                  </Status>
                }
              />
            </Routes>
          </Suspense>
        )}
      </main>
      <footer>AI掘金头条 · 本站内容均为虚构模拟新闻</footer>
    </>
  )
}
history.scrollRestoration = 'manual'
void restore()
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={cache}>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </QueryClientProvider>,
)
