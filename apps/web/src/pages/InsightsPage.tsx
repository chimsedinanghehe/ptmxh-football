import { ArrowSquareOut, Brain, PaperPlaneTilt, ShieldCheck } from "@phosphor-icons/react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api } from "../api";
import type { ChatCitation, ChatStatus, ChatTurn, PathResult } from "../types";

type DisplayMessage = ChatTurn & {
  citations?: ChatCitation[];
  snapshotId?: string;
  grounded?: boolean;
  groundingStatus?: string;
  reasoningType?: string;
  hops?: number;
  paths?: PathResult[];
  networkInsights?: string[];
};

const suggestions = [
  "Rivaldo từng chơi cho những câu lạc bộ nào?",
  "Mối quan hệ giữa Lionel Messi và FC Barcelona là gì?",
  "Những loại quan hệ nào có nhiều edge nhất?",
];

function renderInlineMarkdown(text: string): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g)
    .filter(Boolean)
    .map((part, index) => {
      if (part.startsWith("**") && part.endsWith("**")) {
        return <strong key={index}>{part.slice(2, -2)}</strong>;
      }
      if (part.startsWith("`") && part.endsWith("`")) {
        return <code key={index}>{part.slice(1, -1)}</code>;
      }
      if (/^\[\d+\]$/.test(part)) {
        return <span className="answer-citation" key={index}>{part}</span>;
      }
      return part;
    });
}

function FormattedAnswer({ content }: { content: string }) {
  return (
    <div className="chat-copy formatted-answer">
      {content.split(/\r?\n/).map((rawLine, index) => {
        const line = rawLine.trim();
        if (!line) return <div className="answer-spacer" key={index} />;
        const heading = line.match(/^(#{1,4})\s+(.+)$/);
        if (heading) return <h3 key={index}>{renderInlineMarkdown(heading[2])}</h3>;
        const bullet = line.match(/^[-*]\s+(.+)$/);
        if (bullet) return <div className="answer-bullet" key={index}><span>•</span><p>{renderInlineMarkdown(bullet[1])}</p></div>;
        const numbered = line.match(/^(\d+)\.\s+(.+)$/);
        if (numbered) return <div className="answer-bullet" key={index}><span>{numbered[1]}.</span><p>{renderInlineMarkdown(numbered[2])}</p></div>;
        return <p key={index}>{renderInlineMarkdown(line)}</p>;
      })}
    </div>
  );
}

export function InsightsPage() {
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.chatStatus(controller.signal).then(setStatus).catch((value: unknown) => {
      if (value instanceof DOMException && value.name === "AbortError") return;
      setError(value instanceof Error ? value.message : "Không đọc được trạng thái chatbot");
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function ask(event?: FormEvent) {
    event?.preventDefault();
    const message = question.trim();
    if (!message || busy) return;
    const history = messages.slice(-6).map(({ role, content }) => ({ role, content }));
    setMessages((current) => [...current, { role: "user", content: message }]);
    setQuestion("");
    setError(null);
    setBusy(true);
    try {
      const response = await api.chat(message, history);
      setMessages((current) => [
        ...current,
        {
          role: "assistant",
          content: response.answer,
          citations: response.citations,
          snapshotId: response.snapshot_id,
          grounded: response.grounded,
          groundingStatus: response.grounding_status,
          reasoningType: response.reasoning_type,
          hops: response.hops,
          paths: response.paths,
          networkInsights: response.network_insights,
        },
      ]);
    } catch (value) {
      setError(value instanceof Error ? value.message : "Chatbot không thể trả lời");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-stack insights-page">
      <header className="page-header insights-header">
        <div>
          <span className="eyebrow">AI Insights</span>
          <h1>Hỏi đáp trên accepted graph</h1>
          <p>Câu trả lời dùng facts và evidence từ snapshot hiện tại, kèm nguồn Wikipedia.</p>
        </div>
        <div className={`chat-status ${status?.configured ? "ready" : "missing"}`}>
          <span />
          {status?.configured
            ? `${status.provider} · ${status.model} · đã cấu hình`
            : `Chưa cấu hình API key cho ${status?.provider ?? "provider"}`}
        </div>
        {status?.configured && !status.meets_9b_requirement && (
          <div className="model-rubric-warning">
            Chưa xác minh model ≤9B. Hãy chọn model có tài liệu chính thức và cấu hình LLM_PARAMETER_COUNT_B.
          </div>
        )}
      </header>

      <section className="chat-panel panel">
        <div className="chat-stream" aria-live="polite">
          {messages.length === 0 && (
            <div className="chat-welcome">
              <Brain size={36} weight="duotone" />
              <h2>Khám phá Football KG</h2>
              <p>Hỏi về cầu thủ, huấn luyện viên, câu lạc bộ, đường đi và bằng chứng.</p>
              <div className="chat-suggestions">
                {suggestions.map((item) => (
                  <button key={item} type="button" onClick={() => setQuestion(item)}>{item}</button>
                ))}
              </div>
            </div>
          )}
          {messages.map((message, index) => (
            <article className={`chat-message ${message.role}`} key={`${message.role}-${index}`}>
              <div className="chat-role">{message.role === "user" ? "Bạn" : "Football KG"}</div>
              {message.role === "assistant"
                ? <FormattedAnswer content={message.content} />
                : <div className="chat-copy">{message.content}</div>}
              {message.role === "assistant" && (
                <div className="chat-meta">
                  <span><ShieldCheck size={15} /> {message.groundingStatus ?? (message.grounded ? "fully_grounded" : "insufficient_evidence")}</span>
                  <span>{message.reasoningType} · {message.hops ?? 0} hop</span>
                  <span>Snapshot {message.snapshotId}</span>
                </div>
              )}
              {!!message.paths?.length && (
                <div className="chat-reasoning">
                  <strong>Đường suy luận trên graph</strong>
                  {message.paths.map((path, pathIndex) => (
                    <div className="reasoning-path" key={`${index}-path-${pathIndex}`}>
                      {path.nodes.map((node, nodeIndex) => (
                        <div className="reasoning-step" key={`${pathIndex}-${node.entity_id}`}>
                          <span className="reasoning-node">{node.name}</span>
                          {nodeIndex < path.edges.length && (
                            <span className="reasoning-edge">
                              {path.edges[nodeIndex].source_id === node.entity_id
                                ? `${path.edges[nodeIndex].relation_type} →`
                                : `← ${path.edges[nodeIndex].relation_type}`}
                            </span>
                          )}
                        </div>
                      ))}
                      <small>{path.hops} hop</small>
                    </div>
                  ))}
                </div>
              )}
              {!!message.networkInsights?.length && (
                <div className="chat-network-insights">
                  <strong>Phân tích mạng xã hội</strong>
                  {message.networkInsights.map((insight) => <code key={insight}>{insight}</code>)}
                </div>
              )}
              {!!message.citations?.length && (
                <div className="chat-citations">
                  <strong>Nguồn dẫn</strong>
                  {message.citations.map((citation) => (
                    <a href={citation.url} target="_blank" rel="noreferrer" key={`${index}-${citation.index}`}>
                      <span>[{citation.index}] {citation.sentence}</span>
                      <ArrowSquareOut size={15} />
                    </a>
                  ))}
                </div>
              )}
            </article>
          ))}
          {busy && <div className="chat-thinking"><span /><span /><span /> Đang truy vấn graph và evidence</div>}
          <div ref={endRef} />
        </div>

        {error && <div className="chat-error" role="alert">{error}</div>}
        <form className="chat-composer" onSubmit={ask}>
          <textarea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void ask();
              }
            }}
            maxLength={1000}
            rows={2}
            placeholder="Ví dụ: Rivaldo từng chơi cho những CLB nào?"
            disabled={busy}
          />
          <button type="submit" disabled={busy || !question.trim()} aria-label="Gửi câu hỏi">
            <PaperPlaneTilt size={20} weight="fill" />
          </button>
        </form>
        <div className="chat-disclaimer">AI chỉ diễn giải accepted snapshot; không tạo hoặc sửa knowledge graph.</div>
      </section>
    </div>
  );
}
