import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { SwipeAction, Dialog } from 'antd-mobile'
import { Trash2, CheckCheck } from 'lucide-react'
import { api, me } from './api'
import { clearHistory, usePersonal } from './Account'
import { More, PageHead, Status, notify, refreshPersonal, time, usePages } from './shared'
import type { RecordItem, Settings, Preview, Detail } from './types'

function group(date: string) {
  const day = new Date(date).toDateString()
  const now = new Date()
  if (day === now.toDateString()) return '今天'
  now.setDate(now.getDate() - 1)
  return day === now.toDateString() ? '昨天' : '更早'
}
function useAction() {
  const [busy, setBusy] = useState(false)
  async function perform(url: string, method = 'DELETE') {
    if (busy) return
    setBusy(true)
    try {
      await api(url, { method })
    } catch (e) {
      notify(e)
    } finally {
      await refreshPersonal()
      setBusy(false)
    }
  }
  return { busy, perform }
}
export function Library({ history = false }: { history?: boolean }) {
  const path = me + (history ? '/history' : '/favorites')
  const q = usePages<RecordItem>(path, {}, true)
  const prefs = usePersonal<Settings>(me + '/settings')
  const { busy, perform } = useAction()
  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  let last = ''
  return (
    <section className="panel">
      <PageHead title={history ? '浏览历史' : '我的收藏'}>
        {history && items.length > 0 && (
          <button className="link" onClick={clearHistory}>
            清空
          </button>
        )}
      </PageHead>
      {history && prefs.data?.history_enabled === false && (
        <Link className="hint" to="/settings">
          历史记录已关闭，前往设置开启
        </Link>
      )}
      {!q.data ? (
        <Status error={q.error} retry={q.isError ? () => q.refetch() : undefined} />
      ) : !items.length ? (
        <Status>{history ? '还没有浏览记录' : '还没有收藏新闻'}</Status>
      ) : (
        <>
          {items.map((item) => {
            const date = 'last_viewed_at' in item ? item.last_viewed_at : item.favorited_at
            const today = group(date)
            const heading = history && today !== last
            last = today
            const remove = () => perform(path + '/' + item.news_id)
            const content = (
              <>
                <h3>{item.news?.title || '新闻已下架'}</h3>
                <p>
                  {time(date)}{' '}
                  {'view_count' in item ? ' · 浏览 ' + item.view_count + ' 次' : ' · 收藏'}
                </p>
              </>
            )
            return (
              <div key={item.id}>
                {heading && <h3 className="day">{today}</h3>}
                <SwipeAction
                  rightActions={[{ key: 'remove', text: '移除', color: 'danger', onClick: remove }]}
                >
                  <div className="row">
                    {item.news ? (
                      <Link to={'/news/' + item.news_id}>{content}</Link>
                    ) : (
                      <div>{content}</div>
                    )}
                    <button aria-label="移除" disabled={busy} onClick={remove}>
                      <Trash2 size={18} />
                    </button>
                  </div>
                </SwipeAction>
              </div>
            )
          })}
          <More
            next={q.hasNextPage}
            busy={q.isFetching}
            error={q.isFetchNextPageError}
            load={() => q.fetchNextPage()}
          />
        </>
      )}
    </section>
  )
}
const inbox = me + '/notifications'
const labels = ['', '系统通知', '安全提醒', '互动消息']
export function Inbox() {
  const q = usePages<Preview>(inbox, {}, true)
  const { busy, perform } = useAction()
  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  return (
    <section className="panel">
      <PageHead title="消息通知">
        <button
          className="link"
          disabled={busy}
          onClick={() => perform(inbox + '/read-all', 'PATCH')}
        >
          <CheckCheck size={17} />
          全部已读
        </button>
      </PageHead>
      {!q.data ? (
        <Status error={q.error} retry={q.isError ? () => q.refetch() : undefined} />
      ) : !items.length ? (
        <Status>还没有消息</Status>
      ) : (
        <>
          {items.map((n) => (
            <div className="row" key={n.id}>
              <Link to={'/notifications/' + n.id}>
                <div className="meta">
                  {!n.is_read && <i />}
                  {labels[n.type]} · {time(n.created_at)}
                </div>
                <h3>{n.title}</h3>
                <p>{n.preview}</p>
              </Link>
              <button
                aria-label="删除消息"
                disabled={busy}
                onClick={async () => {
                  if (await Dialog.confirm({ title: '删除这条消息？', confirmText: '删除' }))
                    await perform(inbox + '/' + n.id)
                }}
              >
                <Trash2 size={18} />
              </button>
            </div>
          ))}
          <More
            next={q.hasNextPage}
            busy={q.isFetching}
            error={q.isFetchNextPageError}
            load={() => q.fetchNextPage()}
          />
        </>
      )}
    </section>
  )
}
export function Message() {
  const { id } = useParams()
  const path = inbox + '/' + id
  const q = usePersonal<Detail>(path)
  const read = useRef('')
  const n = q.data
  useEffect(() => {
    if (!n || n.is_read || read.current === n.id || !q.isFetchedAfterMount || q.isError) return
    read.current = n.id
    void api(path + '/read', { method: 'PATCH' })
      .then(refreshPersonal)
      .catch(notify)
  }, [n, path, q.isFetchedAfterMount, q.isError])
  return (
    <section className="panel">
      <PageHead title="消息详情" />
      {n && !q.isError ? (
        <article>
          <h1>{n.title}</h1>
          <div className="meta">
            {labels[n.type]} · {time(n.created_at)}
          </div>
          <p style={{ whiteSpace: 'pre-wrap' }}>{n.content}</p>
        </article>
      ) : (
        <Status error={q.error} retry={q.isError ? () => q.refetch() : undefined} />
      )}
    </section>
  )
}
