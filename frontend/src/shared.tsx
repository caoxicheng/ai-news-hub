import { useEffect, useRef, type ReactNode } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Eye, RefreshCw } from 'lucide-react'
import { Toast } from 'antd-mobile'
import { api, cache, useSession } from './api'
import type { News, Page } from './types'

export const time = (s: string) =>
  new Date(s).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
export const views = (v: number) =>
  v < 10000 ? v.toLocaleString('zh-CN') : (v / 10000).toFixed(1) + '万'
export const notify = (e: unknown) =>
  Toast.show({ content: e instanceof Error ? e.message : String(e), duration: 1800 })
export function refreshPersonal() {
  return cache.invalidateQueries({ queryKey: ['private', useSession.getState().uid] })
}
export function usePages<T>(path: string, params: Record<string, string>, personal = false) {
  const uid = useSession((s) => s.uid)
  return useInfiniteQuery({
    queryKey: personal ? ['private', uid, path, params] : [path, params],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      api<Page<T>>(path, { params: { ...params, cursor: pageParam }, signal }),
    getNextPageParam: (last) => last.next_cursor,
  })
}
export function More({
  next,
  busy,
  error,
  load,
}: {
  next: boolean
  busy: boolean
  error: boolean
  load: () => void
}) {
  const ref = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!ref.current || !next || busy || error) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting) load()
      },
      { rootMargin: '240px' },
    )
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [next, busy, error, load])
  return (
    <button className="more" disabled={busy || !next} ref={ref} onClick={load}>
      {error ? '加载失败，点击重试' : busy ? '正在加载…' : next ? '加载更多' : '已经到底了'}
    </button>
  )
}
export function Status({
  error,
  retry,
  children,
}: {
  error?: Error | null
  retry?: () => void
  children?: ReactNode
}) {
  return (
    <div className="state">
      {error?.message || children || '正在加载…'}
      {retry && (
        <button className="link" onClick={retry}>
          <RefreshCw size={15} />
          重试
        </button>
      )}
    </div>
  )
}
export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  const nav = useNavigate()
  return (
    <div className="pageHead">
      <button aria-label="返回" onClick={() => (window.history.state?.idx ? nav(-1) : nav('/'))}>
        <ArrowLeft size={22} />
      </button>
      <h2>{title}</h2>
      {children}
    </div>
  )
}
export function Meta({ item }: { item: News }) {
  return (
    <div className="meta">
      <span>{item.source}</span>
      <time>{time(item.published_at)}</time>
      <span>
        <Eye size={14} />
        {views(item.view_count)}
      </span>
    </div>
  )
}
export function Card({ item, rank }: { item: News; rank?: number }) {
  const pics = item.cover_images
  return (
    <Link className={'card ' + (pics.length === 1 ? 'single' : '')} to={'/news/' + item.id}>
      <div className="copy">
        <h3>
          {rank && <em>{rank}</em>}
          {item.title}
        </h3>
        {!pics.length && item.summary && <p>{item.summary}</p>}
        {pics.length > 1 && (
          <div className="gallery">
            {pics.map((url) => (
              <img key={url} src={url} loading="lazy" alt="" />
            ))}
          </div>
        )}
        <Meta item={item} />
      </div>
      {pics.length === 1 && <img src={pics[0]} loading="lazy" alt="" />}
    </Link>
  )
}
