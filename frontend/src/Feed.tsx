import { useQuery } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowUpRight, ChevronRight, Flame, Search, X } from 'lucide-react'
import { PullToRefresh } from 'antd-mobile'
import { api } from './api'
import type { News, Category } from './types'
import { Card, Meta, More, Status, usePages } from './shared'
import styles from './Feed.module.css'

const offsets = new Map<string, number>()
function Stream({ category, keyword }: { category: string; keyword: string }) {
  const key = category + '|' + keyword
  const feed = usePages<News>('/news', {
    ...(category ? { category_id: category } : {}),
    ...(keyword ? { keyword } : {}),
  })
  const rows = feed.data?.pages.flatMap((p) => p.items) ?? []
  useLayoutEffect(() => {
    window.scrollTo(0, offsets.get(key) ?? 0)
    return () => {
      offsets.set(key, window.scrollY)
      if (offsets.size > 50) offsets.delete(offsets.keys().next().value!)
    }
  }, [key])
  if (!feed.data)
    return <Status error={feed.error} retry={feed.isError ? () => feed.refetch() : undefined} />
  return (
    <PullToRefresh onRefresh={() => feed.refetch()}>
      {rows.length === 0 ? (
        <Status>没有找到相关新闻，换个关键词或频道试试</Status>
      ) : (
        rows.map((item, index) =>
          index === 0 && !keyword && !category ? (
            <Link className={styles.lead} key={item.id} to={'/news/' + item.id}>
              <div>
                <strong>今日头条</strong>
                {item.title.includes('｜') && <small> {item.title.split('｜')[0]}</small>}
                <h1>{item.title.slice(item.title.indexOf('｜') + 1)}</h1>
                <Meta item={item} />
              </div>
              <ArrowUpRight className={styles.open} size={21} />
            </Link>
          ) : (
            <Card key={item.id} item={item} />
          ),
        )
      )}
      {rows.length > 0 && (
        <More
          next={feed.hasNextPage}
          busy={feed.isFetching}
          error={feed.isFetchNextPageError}
          load={() => feed.fetchNextPage()}
        />
      )}
    </PullToRefresh>
  )
}
export function Hot({ compact = false }: { compact?: boolean }) {
  const [wide, setWide] = useState(() => window.matchMedia('(min-width:961px)').matches)
  useEffect(() => {
    const media = window.matchMedia('(min-width:961px)')
    const resize = () => setWide(media.matches)
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  const hot = useQuery({
    queryKey: ['hot'],
    enabled: !compact || wide,
    queryFn: ({ signal }) => api<News[]>('/news/hot', { signal }),
  })
  return (
    <section className={compact ? styles.side : 'panel'}>
      <div className={styles.hotTitle}>
        <Flame size={22} color="#fc643d" fill="#ffebe1" />
        <h2>热点榜</h2>
        {compact ? (
          <Link to="/hot">
            查看全部
            <ChevronRight size={15} />
          </Link>
        ) : (
          <small>阅读量排名 · TOP 20</small>
        )}
      </div>
      {!hot.data ? (
        <Status error={hot.error} retry={hot.isError ? () => hot.refetch() : undefined} />
      ) : hot.data.length === 0 ? (
        <Status>暂无热点</Status>
      ) : (
        hot.data.slice(0, compact ? 8 : 20).map((item, i) =>
          compact ? (
            <Link className={styles.ranked} to={'/news/' + item.id} key={item.id}>
              <em>{i + 1}</em>
              <span>{item.title}</span>
            </Link>
          ) : (
            <Card item={item} rank={i + 1} key={item.id} />
          ),
        )
      )}
    </section>
  )
}
export default function Feed() {
  const [params, setParams] = useSearchParams()
  const category = params.get('category') || ''
  const keyword = params.get('q') || ''
  const [input, setInput] = useState(keyword)
  const current = useRef<HTMLButtonElement>(null)
  const cats = useQuery({ queryKey: ['categories'], queryFn: () => api<Category[]>('/categories') })
  useLayoutEffect(() => {
    setInput(keyword)
  }, [keyword])
  useLayoutEffect(() => {
    // 只滚动横向频道栏，避免覆盖列表恢复的纵向阅读位置。
    const button = current.current
    const strip = button?.parentElement
    if (button && strip) {
      const rect = button.getBoundingClientRect()
      const bounds = strip.getBoundingClientRect()
      if (rect.right > bounds.right || rect.left < bounds.left)
        strip.scrollLeft += rect.left - bounds.left - (bounds.width - rect.width) / 2
    }
  }, [category, cats.data])
  function filter(id: string, q: string) {
    setParams({ ...(id ? { category: id } : {}), ...(q ? { q } : {}) }, { replace: true })
  }
  return (
    <div className={styles.grid}>
      <section className={'panel ' + styles.feed}>
        <div className={styles.controls}>
          <form
            role="search"
            onSubmit={(e) => {
              e.preventDefault()
              filter(category, input.trim())
              ;(document.activeElement as HTMLElement)?.blur()
            }}
          >
            <Search size={18} />
            <input
              aria-label="搜索新闻"
              placeholder="搜索新闻标题"
              maxLength={50}
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            {(input || keyword) && (
              <button
                aria-label="清除搜索"
                type="button"
                onClick={() => {
                  setInput('')
                  filter(category, '')
                }}
              >
                <X size={17} />
              </button>
            )}
            <button type="submit">搜索</button>
          </form>
          <div className={styles.tabs}>
            {[{ id: 0, name: keyword ? '全部' : '推荐' }, ...(cats.data ?? [])].map((c) => {
              const id = c.id ? String(c.id) : ''
              return (
                <button
                  ref={category === id ? current : null}
                  key={id}
                  aria-pressed={category === id}
                  onClick={() => {
                    filter(id, keyword)
                    if (id === category) window.scrollTo(0, 0)
                  }}
                >
                  {c.name}
                </button>
              )
            })}
            {cats.isError && <button onClick={() => cats.refetch()}>重试加载分类</button>}
          </div>
        </div>
        <Stream key={category + '|' + keyword} category={category} keyword={keyword} />
      </section>
      <Hot compact />
    </div>
  )
}
