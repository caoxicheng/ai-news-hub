import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUp, ArrowUpRight, History, Plus, Sparkles, Square, Trash2 } from 'lucide-react'
import { api, chatStream, me } from './api'
import { notify } from './shared'
import './chat.css'

type Source = { id: string; title: string; quote: string }
type Turn = { question: string; answer: string; sources: Source[] }
type ChatInfo = { id: string; title: string; turns: number }
const path = me + '/chats'
const examples = ['旧手机是怎么变成候鸟观察相机的？', '我可以叫你小A吗？', '看看站内热点新闻']

export default function Chat() {
  const [list, setList] = useState<ChatInfo[]>([])
  const [show, setShow] = useState(false)
  const [chat, setChat] = useState<{ id?: string; turns: number }>({
    turns: 0,
  })
  const [items, setItems] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const [status, setStatus] = useState('')
  const [partial, setPartial] = useState<Turn>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ctrl = useRef<AbortController>()
  const log = useRef<HTMLDivElement>(null)
  useEffect(() => () => ctrl.current?.abort(), [])
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [items, partial, status])
  function reset() {
    setChat({ turns: 0 })
    setItems([])
    setShow(false)
    setError('')
    setDraft('')
  }
  async function history() {
    if (show) {
      setShow(false)
      return
    }
    setBusy(true)
    try {
      setList(await api<ChatInfo[]>(path))
      setShow(true)
    } catch (e) {
      notify(e)
    } finally {
      setBusy(false)
    }
  }
  async function open(id: string) {
    setBusy(true)
    try {
      const data = await api<{ turns: number; items: Turn[] }>(path + '/' + id)
      setItems(data.items)
      setChat({ id, turns: data.turns })
      setShow(false)
      setError('')
      setDraft('')
    } catch (e) {
      notify(e)
    } finally {
      setBusy(false)
    }
  }
  async function remove(id: string) {
    if (!window.confirm('删除这个会话和其中的所有问答？')) return
    setBusy(true)
    try {
      await api(path + '/' + id, { method: 'DELETE' })
      setList(list.filter((c) => c.id !== id))
      if (chat.id === id) reset()
    } catch (e) {
      notify(e)
    } finally {
      setBusy(false)
    }
  }
  async function ask(input: string) {
    const question = input.trim()
    if (!question || busy) return
    const controller = new AbortController()
    ctrl.current = controller
    setDraft('')
    setBusy(true)
    setError('')
    setStatus('正在连接')
    let turn: Turn = { question, answer: '', sources: [] }
    setPartial(turn)
    try {
      const reader = await chatStream(
        {
          chat_id: chat.id,
          turns: chat.turns,
          question,
          utc_offset_minutes: -new Date().getTimezoneOffset(),
        },
        controller.signal,
      )
      let buffer = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) throw new Error('连接已断开，请重新打开会话核对结果')
        buffer += value
        const frames = buffer.split('\n\n')
        buffer = frames.pop()!
        for (const frame of frames) {
          if (!frame.startsWith('data: ')) continue
          const { type, data } = JSON.parse(frame.slice(6))
          if (type === 'error') throw new Error(data)
          if (type === 'status') setStatus(data)
          if (type === 'point') {
            turn = {
              question,
              answer: [turn.answer, data.text].filter(Boolean).join('\n'),
              sources: data.source ? [...turn.sources, data.source] : turn.sources,
            }
            setPartial(turn)
          }
          if (type === 'done') {
            setItems([...items, turn])
            setChat(data)
            return
          }
        }
      }
    } catch (e) {
      setDraft(question)
      setError(
        controller.signal.aborted ? '已停止回答' : e instanceof Error ? e.message : '问答失败',
      )
    } finally {
      setBusy(false)
      setStatus('')
      setPartial(undefined)
      ctrl.current = undefined
    }
  }
  return (
    <section className="panel chat">
      <div className="chatBar">
        <Sparkles size={21} />
        <strong>新闻问答</strong>
        <button disabled={busy} onClick={history}>
          <History size={17} />
          {show ? '返回' : '历史'}
        </button>
        <button disabled={busy} onClick={reset}>
          <Plus size={18} />
          新对话
        </button>
      </div>
      <div className="chatLog" ref={log}>
        {show ? (
          <>
            {!list.length && <p>还没有问答记录</p>}
            {list.map((c) => (
              <div className="chatRow" key={c.id}>
                <button disabled={busy} onClick={() => open(c.id)}>
                  {c.title}
                </button>
                <small>{c.turns} 轮</small>
                <button disabled={busy} aria-label="删除会话" onClick={() => remove(c.id)}>
                  <Trash2 size={17} />
                </button>
              </div>
            ))}
          </>
        ) : (
          <>
            {!items.length && !partial && (
              <div className="chatIntro">
                <Sparkles size={32} />
                <h2>今天想聊点什么？</h2>
                <p>查站内模拟新闻、聊日常，或让我帮你算一算</p>
                {examples.map((q) => (
                  <button disabled={busy} key={q} onClick={() => ask(q)}>
                    {q}
                    <ArrowUpRight size={16} />
                  </button>
                ))}
                <small className="chatMemory">
                  试试“我可以叫你小A吗”或“以后叫我小林吧”。新对话也会记得，发“忘记称呼”可清除。
                </small>
              </div>
            )}
            {(partial ? [...items, partial] : items).map((turn, i) => (
              <div className="chatTurn" key={i}>
                <p>{turn.question}</p>
                {turn.answer && <div>{turn.answer}</div>}
                {turn.sources.map((s, j) => (
                  <Link className="chatSource" key={j} to={'/news/' + s.id}>
                    <strong>
                      {j + 1} · {s.title}
                    </strong>
                    <span>{s.quote}</span>
                  </Link>
                ))}
              </div>
            ))}
            <p role="status">{status || error}</p>
          </>
        )}
      </div>
      {!show && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void ask(draft)
          }}
        >
          <textarea
            aria-label="输入新闻问题"
            placeholder="输入问题，或继续追问…"
            disabled={busy}
            maxLength={500}
            rows={2}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                void ask(draft)
              }
            }}
          />
          {partial ? (
            <button
              type="button"
              key="stop"
              aria-label="停止回答"
              onClick={() => ctrl.current?.abort()}
            >
              <Square size={16} />
            </button>
          ) : (
            <button type="submit" key="send" aria-label="发送" disabled={busy || !draft.trim()}>
              <ArrowUp size={22} />
            </button>
          )}
        </form>
      )}
    </section>
  )
}
