import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { Bookmark, Share2 } from 'lucide-react'
import Markdown from 'react-markdown'
import { api, me, useSession, cache } from './api'
import { Card, Meta, PageHead, Status, notify } from './shared'
import type { Article, News } from './types'

export default function ArticleView() {
  const { id } = useParams()
  const uid = useSession((s) => s.uid)
  const { state } = useLocation()
  const nav = useNavigate()
  const url = '/news/' + id
  const key = ['private', uid, url]
  const valid = /^[1-9]\d{0,19}$/.test(id || '')
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => api<Article>(url, { signal }),
    enabled: valid,
    staleTime: 0,
  })
  const related = useQuery({
    queryKey: ['related', id],
    queryFn: () => api<News[]>(url + '/related'),
    enabled: valid,
  })
  const [saving, setSaving] = useState(false)
  const seen = useRef(false)
  const resumed = useRef(false)
  const item = query.data
  async function save() {
    if (!uid) {
      nav('/login', { state: { from: url, save: true } })
      return
    }
    if (!item || saving) return
    setSaving(true)
    const want = !item.is_favorited
    cache.setQueryData(key, { ...item, is_favorited: want })
    try {
      await api(me + '/favorites/' + id, { method: want ? 'PUT' : 'DELETE' })
      notify(want ? '已收藏' : '已取消收藏')
    } catch (e) {
      if (useSession.getState().uid === uid) cache.setQueryData(key, item)
      notify(e)
    } finally {
      setSaving(false)
      void cache.invalidateQueries({ queryKey: ['private', uid, me + '/favorites'] })
      void cache.invalidateQueries({ queryKey: ['private', uid, me + '/favorites/count'] })
      void cache.invalidateQueries({ queryKey: key })
    }
  }
  useEffect(() => {
    if (!item || !query.isFetchedAfterMount || query.isError) return
    if (!seen.current) {
      seen.current = true
      void api(url + '/views', { method: 'POST' })
        .then(() => cache.invalidateQueries({ queryKey: ['private', uid, me + '/history'] }))
        .catch(() => {})
    }
    if (state?.save && uid && !resumed.current) {
      resumed.current = true
      nav(url, { replace: true, state: null })
      if (!item.is_favorited) void save()
    }
  }, [item, query.isFetchedAfterMount, query.isError, uid, state])
  async function share() {
    try {
      if (navigator.share) await navigator.share({ title: item?.title, url: location.href })
      else {
        await navigator.clipboard.writeText(location.href)
        notify('链接已复制')
      }
    } catch (e) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) notify('请复制地址栏中的链接')
    }
  }
  return (
    <section className="panel">
      <PageHead title="新闻详情">
        <button aria-label="分享" onClick={share}>
          <Share2 size={20} />
        </button>
      </PageHead>
      {!valid ? (
        <Status>新闻链接无效</Status>
      ) : query.isError || !query.isFetchedAfterMount || !item ? (
        <Status error={query.error} retry={query.isError ? () => query.refetch() : undefined} />
      ) : (
        <>
          <article>
            <h1>{item.title}</h1>
            <Meta item={item} />
            <Markdown
              skipHtml
              components={{
                img: ({ src, alt }) =>
                  src?.startsWith('/images/news/') ? <img src={src} alt={alt} /> : null,
              }}
            >
              {item.content}
            </Markdown>
            <button
              className={'save ' + (item.is_favorited ? 'saved' : '')}
              disabled={saving}
              onClick={save}
            >
              <Bookmark size={18} fill={item.is_favorited ? 'currentColor' : 'none'} />
              {item.is_favorited ? '已收藏' : '收藏新闻'}
            </button>
          </article>
          {!!related.data?.length && (
            <>
              <h2 className="sectionTitle">相关推荐</h2>
              {related.data.map((n) => (
                <Card key={n.id} item={n} />
              ))}
            </>
          )}
        </>
      )}
    </section>
  )
}
