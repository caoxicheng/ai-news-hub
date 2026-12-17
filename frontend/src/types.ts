export type Page<T> = {
  items: T[]
  page_size: number
  has_more: boolean
  next_cursor: string | null
}
export type News = {
  id: string
  category_id: number
  title: string
  summary: string | null
  cover_images: string[]
  source: string
  published_at: string
  view_count: number
}
export type Article = News & { content: string; is_favorited: boolean }
export type Category = { id: number; name: string }
export type Profile = { id: string; nickname: string; username: string; avatar: string | null }
export type Token = { access_token: string; user: Profile }
export type Settings = { history_enabled: boolean; notification_enabled: boolean }
export type RecordItem = {
  id: string
  news_id: string
  news: News | null
  is_available: boolean
} & (
  { favorited_at: string } | { last_viewed_at: string; view_count: number; first_viewed_at: string }
)
export type Notice = {
  id: string
  type: 1 | 2 | 3
  title: string
  created_at: string
  is_read: boolean
  read_at: string | null
}
export type Preview = Notice & { preview: string }
export type Detail = Notice & { content: string }
