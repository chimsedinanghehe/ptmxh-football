import { ArrowSquareOut, Brain, Graph, PaperPlaneTilt, ShieldCheck } from "@phosphor-icons/react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api } from "../api";
import { ReasoningPanel, hasReasoning } from "../components/ReasoningPanel";
import { relationLabel } from "../displayLabels";
import type {
  ChatCitation, ChatClarification, ChatEntitySelection, ChatStatus, ChatTurn, EntitySummary, PathResult, ReasoningEdge,
} from "../types";

type QuestionRequest = { message: string; history: ChatTurn[]; selections: ChatEntitySelection[] };

type DisplayMessage = ChatTurn & {
  citations?: ChatCitation[];
  snapshotId?: string;
  grounded?: boolean;
  groundingStatus?: string;
  reasoningType?: string;
  hops?: number;
  paths?: PathResult[];
  reasoningEdges?: ReasoningEdge[];
  entities?: EntitySummary[];
  networkInsights?: string[];
  clarification?: ChatClarification;
  followUps?: string[];
  request?: QuestionRequest;
};

const suggestions = [
  "Rivaldo từng chơi cho những câu lạc bộ nào?",
  "Mối quan hệ giữa Lionel Messi và FC Barcelona là gì?",
  "Những loại quan hệ nào xuất hiện nhiều nhất?",
];

function evidenceStatus(value?: string, grounded?: boolean) {
  return value === "fully_grounded" || (!value && grounded)
    ? "Có dẫn chứng"
    : "Chưa đủ dẫn chứng";
}

function retainEntitySelections(question: string, selections: ChatEntitySelection[]) {
  const normalizedWords = (value: string) => value
    .toLowerCase()
    .replace(/đ/g, "d")
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .match(/[a-z0-9]+/g)?.join(" ") ?? "";
  const text = ` ${normalizedWords(question)} `;
  return selections.filter(({ mention }) => {
    const name = normalizedWords(mention);
    return name !== "" && !text.includes(` ${name} `);
  });
}

type ShowSource = (citationIndex: number) => void;

function renderInlineMarkdown(text: string, onCite?: ShowSource): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`|\[\d+(?:,\s*\d+)*\])/g)
    .filter(Boolean)
    .map((part, index) => {
      if (part.startsWith("**") && part.endsWith("**")) {
        return <strong key={index}>{part.slice(2, -2)}</strong>;
      }
      if (part.startsWith("`") && part.endsWith("`")) {
        return <code key={index}>{part.slice(1, -1)}</code>;
      }
      if (/^\[\d+(?:,\s*\d+)*\]$/.test(part)) {
        if (!onCite) return <span className="answer-citation" key={index}>{part}</span>;
        const numbers = part.slice(1, -1).split(",").map((value) => parseInt(value, 10));
        return (
          <span className="answer-citation" key={index}>
            [{numbers.map((number, position) => (
              <span key={number}>
                {position > 0 && ", "}
                <button type="button" onClick={() => onCite(number)}>{number}</button>
              </span>
            ))}]
          </span>
        );
      }
      return part;
    });
}

function FormattedAnswer({ content, onCite }: { content: string; onCite?: ShowSource }) {
  const inline = (text: string) => renderInlineMarkdown(text, onCite);
  return (
    <div className="chat-copy formatted-answer">
      {content.split(/\r?\n/).map((rawLine, index) => {
        const line = rawLine.trim();
        if (!line) return <div className="answer-spacer" key={index} />;
        const heading = line.match(/^(#{1,4})\s+(.+)$/);
        if (heading) return <h3 key={index}>{inline(heading[2])}</h3>;
        const bullet = line.match(/^[-*]\s+(.+)$/);
        if (bullet) return <div className="answer-bullet" key={index}><span>•</span><p>{inline(bullet[1])}</p></div>;
        const numbered = line.match(/^(\d+)\.\s+(.+)$/);
        if (numbered) return <div className="answer-bullet" key={index}><span>{numbered[1]}.</span><p>{inline(numbered[2])}</p></div>;
        return <p key={index}>{inline(line)}</p>;
      })}
    </div>
  );
}

type AssistantAnswerProps = {
  message: DisplayMessage;
  reasoningOpen: boolean;
  onToggleReasoning: () => void;
};

function AssistantAnswer({ message, reasoningOpen, onToggleReasoning }: AssistantAnswerProps) {
  const citations = message.citations ?? [];
  const reasoning = hasReasoning(message);
  const [tab, setTab] = useState<"answer" | "sources">("answer");
  const [focused, setFocused] = useState<number | null>(null);
  const showSource: ShowSource = (citationIndex) => {
    setFocused(citationIndex);
    setTab("sources");
  };
  return (
    <>
      {(citations.length > 0 || reasoning) && (
        <div className="answer-tabs">
          <div role="tablist">
            <button type="button" role="tab" aria-selected={tab === "answer"} onClick={() => setTab("answer")}>Trả lời</button>
            {citations.length > 0 && (
              <button type="button" role="tab" aria-selected={tab === "sources"} onClick={() => { setFocused(null); setTab("sources"); }}>
                Nguồn dẫn <span>{citations.length}</span>
              </button>
            )}
          </div>
          {reasoning && (
            <button type="button" className="reasoning-toggle" aria-pressed={reasoningOpen} onClick={onToggleReasoning}>
              <Graph size={14} /> {reasoningOpen ? "Ẩn suy luận" : "Suy luận"}
            </button>
          )}
        </div>
      )}
      {tab === "sources" ? (
        <div className="chat-citations" role="tabpanel">
          {citations.map((citation) => (
            <a
              href={citation.url}
              target="_blank"
              rel="noreferrer"
              key={citation.index}
              className={focused === citation.index ? "focused" : undefined}
              ref={focused === citation.index ? (node) => node?.scrollIntoView({ block: "nearest" }) : undefined}
            >
              <span>[{citation.index}] {citation.sentence}</span>
              <ArrowSquareOut size={15} />
            </a>
          ))}
        </div>
      ) : (
        <div role={citations.length > 0 ? "tabpanel" : undefined}>
          <FormattedAnswer content={message.content} onCite={citations.length > 0 ? showSource : undefined} />
          {!!message.paths?.length && (
            <div className="chat-reasoning">
              <strong>Đường liên kết</strong>
              {message.paths.map((path, pathIndex) => (
                <div className="reasoning-path" key={pathIndex}>
                  {path.nodes.map((node, nodeIndex) => (
                    <div className="reasoning-step" key={`${pathIndex}-${node.entity_id}`}>
                      <span className="reasoning-node">{node.name}</span>
                      {nodeIndex < path.edges.length && (
                        <span className="reasoning-edge">
                          {path.edges[nodeIndex].source_id === node.entity_id
                            ? `${relationLabel(path.edges[nodeIndex].relation_type)} →`
                            : `← ${relationLabel(path.edges[nodeIndex].relation_type)}`}
                        </span>
                      )}
                    </div>
                  ))}
                  <small>{path.hops} bước</small>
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
        </div>
      )}
    </>
  );
}

export function InsightsPage() {
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Câu trả lời đang hiện quá trình suy luận ở khung bên phải; null là khung đang đóng.
  const [reasoningFor, setReasoningFor] = useState<number | null>(null);
  const latestReasoning = messages.map(hasReasoning).lastIndexOf(true);
  const reasoningMessage = reasoningFor === null ? undefined : messages[reasoningFor];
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

  // Khung đang mở thì đi theo câu trả lời mới nhất có đồ thị suy luận.
  useEffect(() => {
    if (latestReasoning >= 0) setReasoningFor((open) => (open === null ? null : latestReasoning));
  }, [latestReasoning]);

  async function ask(event?: FormEvent, preset?: string) {
    event?.preventDefault();
    const message = (preset ?? question).trim();
    if (!message || busy) return;
    const recentMessages = messages.slice(-6);
    const history = recentMessages.map(({ role, content, state }) => ({ role, content, state }));
    const priorRequest = recentMessages.reverse().find((turn) => turn.request)?.request;
    const selections = retainEntitySelections(message, priorRequest?.selections ?? []);
    setMessages((current) => [...current, { role: "user", content: message }]);
    setQuestion("");
    await send({ message, history, selections });
  }

  async function send(request: QuestionRequest, selectedName?: string) {
    setError(null);
    setBusy(true);
    try {
      const response = await api.chat(request.message, request.history, undefined, request.selections);
      setMessages((current) => {
        const next: DisplayMessage[] = [...current];
        if (selectedName) next.push({ role: "user", content: selectedName });
        next.push({
          role: "assistant", content: response.answer, citations: response.citations,
          snapshotId: response.snapshot_id, grounded: response.grounded,
          groundingStatus: response.grounding_status, reasoningType: response.reasoning_type,
          hops: response.hops, paths: response.paths, networkInsights: response.network_insights,
          reasoningEdges: response.reasoning_edges ?? [], entities: response.entities,
          clarification: response.clarification ?? undefined, followUps: response.follow_ups,
          request, state: response.state,
        });
        return next;
      });
    } catch (value) {
      setError(value instanceof Error ? value.message : "Chatbot không thể trả lời");
    } finally {
      setBusy(false);
    }
  }

  function selectEntity(message: DisplayMessage, choice: { entity_id: string; name: string }) {
    if (busy || !message.request || !message.clarification) return;
    const { request, clarification } = message;
    const mention = clarification.mention;
    const selections = request.selections.filter((item) => item.mention !== mention);
    void send({ ...request, selections: [...selections, { mention, entity_id: choice.entity_id }] }, choice.name);
  }

  return (
    <div className="page-stack insights-page">
      <header className="page-header insights-header">
        <div>
          <h1>Hỏi đáp về mạng quan hệ</h1>
        </div>
        <div className={`chat-status ${status?.configured ? "ready" : "missing"}`}>
          <span />
          {status === null ? "Đang kiểm tra..." : status.configured ? "Sẵn sàng" : "Chưa sẵn sàng"}
        </div>
        {status?.configured && !status.meets_9b_requirement && (
          <div className="model-rubric-warning">
            Cấu hình AI chưa được xác minh theo yêu cầu của dự án.
          </div>
        )}
      </header>

      <div className={`chat-workspace${reasoningMessage ? " split" : ""}`}>
      <section className="chat-panel panel">
        <div className="chat-stream" aria-live="polite">
          {messages.length === 0 && (
            <div className="chat-welcome">
              <Brain size={36} weight="duotone" />
              <h2>Bạn muốn tìm hiểu điều gì?</h2>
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
                ? (
                  <AssistantAnswer
                    message={message}
                    reasoningOpen={reasoningFor === index}
                    onToggleReasoning={() => setReasoningFor((open) => (open === index ? null : index))}
                  />
                )
                : <div className="chat-copy">{message.content}</div>}
              {message.clarification && message.request && index === messages.length - 1 && (
                <div className="chat-suggestions">
                  {message.clarification.choices.map((choice) => (
                    <button key={choice.entity_id} type="button" disabled={busy} onClick={() => selectEntity(message, choice)}>
                      {choice.name}
                    </button>
                  ))}
                </div>
              )}
              {message.role === "assistant" && !message.clarification && (
                <div className="chat-meta">
                  <span><ShieldCheck size={15} /> {evidenceStatus(message.groundingStatus, message.grounded)}</span>
                  {!!message.hops && <span>{message.hops} bước</span>}
                </div>
              )}
              {!!message.followUps?.length && index === messages.length - 1 && !busy && (
                <div className="chat-follow-ups">
                  <strong>Bạn có thể hỏi tiếp</strong>
                  <div className="chat-suggestions">
                    {message.followUps.map((item) => (
                      <button key={item} type="button" onClick={() => void ask(undefined, item)}>{item}</button>
                    ))}
                  </div>
                </div>
              )}
            </article>
          ))}
          {busy && <div className="chat-thinking"><span /><span /><span /> Đang tìm câu trả lời...</div>}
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
      </section>
      {reasoningMessage && (
        <ReasoningPanel
          edges={reasoningMessage.reasoningEdges ?? []}
          paths={reasoningMessage.paths ?? []}
          focus={reasoningMessage.entities ?? []}
          citations={reasoningMessage.citations ?? []}
          onClose={() => setReasoningFor(null)}
        />
      )}
      </div>
    </div>
  );
}
