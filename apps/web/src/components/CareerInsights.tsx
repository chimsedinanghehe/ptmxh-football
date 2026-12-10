import { ArrowsLeftRight, Baby, Timer } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "./States";
import type {
  CareerStint,
  ClubAgeInsight,
  ClubPairInsight,
  EntitySummary,
  RecruitmentAgeResponse,
  SharedPlayersResponse,
} from "../types";
import "./CareerInsights.css";

const AGE_AXIS = { min: 15, max: 40 };
const formatAge = (value: number) => new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 }).format(value);
const WINDOWS = [
  { label: "1990–2025", fromYear: 1990, toYear: 2025 },
  { label: "2000–2025", fromYear: 2000, toYear: 2025 },
  { label: "2010–2025", fromYear: 2010, toYear: 2025 },
];

type Load<T> = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: T };

export function useApi<T>(fetcher: (signal: AbortSignal) => Promise<T>, deps: unknown[]): Load<T> {
  const [state, setState] = useState<Load<T>>({ status: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    fetcher(controller.signal)
      .then((data) => setState({ status: "ready", data }))
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", message: cause instanceof Error ? cause.message : "Lỗi không xác định" });
      });
    return () => controller.abort();
  }, deps);
  return state;
}

export function PlayerName({ entity }: { entity: EntitySummary }) {
  return entity.wikipedia_url
    ? <a href={entity.wikipedia_url} target="_blank" rel="noreferrer">{entity.name}</a>
    : <span>{entity.name}</span>;
}

function stintLabel(stint: CareerStint) {
  const years = stint.start_year
    ? `${stint.start_year}${stint.end_year && stint.end_year !== stint.start_year ? `–${stint.end_year}` : ""}`
    : "chưa rõ năm";
  return stint.relation_type === "LOANED_TO" ? `${years} · cho mượn` : years;
}

function Stints({ stints }: { stints: CareerStint[] }) {
  return (
    <span className="pi-stints">
      {stints.map((stint) => (
        <a
          key={stint.edge_id}
          className={stint.relation_type === "LOANED_TO" ? "pi-loan" : ""}
          href={stint.source_url ?? undefined}
          target="_blank"
          rel="noreferrer"
          title="Mở trang nguồn của giai đoạn này"
        >
          {stintLabel(stint)}
        </a>
      ))}
    </span>
  );
}

function PairDetail({ pair }: { pair: ClubPairInsight }) {
  return (
    <div className="pi-pair-detail">
      <h3>{pair.club_a.name} ↔ {pair.club_b.name}</h3>
      <p className="pi-muted">
        {pair.shared_count} cầu thủ được ghi nhận ở cả hai CLB, trên tổng {pair.club_a_players} cầu thủ của{" "}
        {pair.club_a.name} và {pair.club_b_players} cầu thủ của {pair.club_b.name}.
      </p>
      <table className="pi-table">
        <thead>
          <tr><th>Cầu thủ</th><th>{pair.club_a.name}</th><th>{pair.club_b.name}</th></tr>
        </thead>
        <tbody>
          {pair.players.map((item) => (
            <tr key={item.player.entity_id}>
              <td><PlayerName entity={item.player} /></td>
              <td><Stints stints={item.stints_at_a} /></td>
              <td><Stints stints={item.stints_at_b} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function SharedPlayersSection({ communityId }: { communityId?: string }) {
  const [includeLoans, setIncludeLoans] = useState(true);
  const [selected, setSelected] = useState(0);
  const state = useApi<SharedPlayersResponse>(
    (signal) => api.sharedPlayers({ includeLoans, communityId, limit: communityId ? 8 : 15 }, signal),
    [includeLoans, communityId],
  );
  useEffect(() => setSelected(0), [includeLoans, communityId]);

  return (
    <section className="panel pi-section">
      <div className="panel-heading">
        <div>
          <h2><ArrowsLeftRight size={18} /> {communityId ? "Điều gì gắn kết nhóm này?" : "CLB nào chia sẻ nhiều cầu thủ nhất?"}</h2>
          <span>
            {communityId
              ? "Các cặp CLB trong nhóm có nhiều cầu thủ chung nhất: đó là những đường dây giữ nhóm lại với nhau."
              : "Cặp CLB có nhiều cầu thủ chung thường là đội B với đội một, cùng chủ sở hữu, hoặc cùng vùng và cùng giải."}
          </span>
        </div>
        <label className="pi-toggle">
          <input type="checkbox" checked={includeLoans} onChange={(event) => setIncludeLoans(event.target.checked)} />
          Tính cả cho mượn
        </label>
      </div>
      {state.status === "loading" && <LoadingBlock label="Đang tính cặp CLB..." />}
      {state.status === "error" && <ErrorBlock message={state.message} />}
      {state.status === "ready" && (state.data.pairs.length === 0
        ? <EmptyBlock title="Chưa có cặp CLB" message={communityId ? "Trong nhóm chưa có cặp CLB nào chung từ 3 cầu thủ trở lên." : "Snapshot chưa đủ cầu thủ có dữ liệu sự nghiệp."} />
        : (
          <>
            <p className="pi-headline">
              <strong>{state.data.pairs[0].club_a.name}</strong> và <strong>{state.data.pairs[0].club_b.name}</strong>{" "}
              có chung {state.data.pairs[0].shared_count} cầu thủ, nhiều nhất {communityId ? "trong nhóm" : "trong dữ liệu"}.
            </p>
            <div className="pi-pair-layout">
              <ol className="pi-pair-list">
                {state.data.pairs.map((pair, index) => (
                  <li key={`${pair.club_a.entity_id}|${pair.club_b.entity_id}`}>
                    <button
                      type="button"
                      className={index === selected ? "active" : ""}
                      onClick={() => setSelected(index)}
                    >
                      <span>{pair.club_a.name} ↔ {pair.club_b.name}</span>
                      <strong>{pair.shared_count}</strong>
                      <span className="pi-bar" aria-hidden="true">
                        <span style={{ width: `${(pair.shared_count / state.data.pairs[0].shared_count) * 100}%` }} />
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
              <PairDetail pair={state.data.pairs[Math.min(selected, state.data.pairs.length - 1)]} />
            </div>
            <p className="pi-note">{state.data.method_note}</p>
          </>
        ))}
    </section>
  );
}

function AgeRange({ club }: { club: ClubAgeInsight }) {
  const span = AGE_AXIS.max - AGE_AXIS.min;
  const position = (age: number) => `${((Math.min(Math.max(age, AGE_AXIS.min), AGE_AXIS.max) - AGE_AXIS.min) / span) * 100}%`;
  return (
    <span className="pi-age-axis" aria-label={`Khoảng tuổi giữa ${club.q1_age} và ${club.q3_age}`}>
      <span className="pi-age-iqr" style={{ left: position(club.q1_age), right: `calc(100% - ${position(club.q3_age)})` }} />
      <span className="pi-age-median" style={{ left: position(club.median_age) }} />
    </span>
  );
}

function ClubAgeList({ title, clubs, side }: { title: string; clubs: ClubAgeInsight[]; side: "youngest" | "oldest" }) {
  return (
    <div className="pi-age-column">
      <h3>{title}</h3>
      <ul>
        {clubs.map((club) => (
          <li key={club.club.entity_id}>
            <div className="pi-age-row">
              <span>{club.club.name}</span>
              <strong>{formatAge(club.median_age)} tuổi</strong>
            </div>
            <AgeRange club={club} />
            <p className="pi-muted">
              {club.signings} lượt · ví dụ:{" "}
              {club[side].map((signing, index) => (
                <span key={signing.edge_id}>
                  {index > 0 && ", "}
                  <PlayerName entity={signing.player} /> ({signing.age} tuổi, {signing.start_year})
                </span>
              ))}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function RecruitmentAgeSection() {
  const [windowIndex, setWindowIndex] = useState(1);
  const period = WINDOWS[windowIndex];
  const state = useApi<RecruitmentAgeResponse>(
    (signal) => api.recruitmentAge({ fromYear: period.fromYear, toYear: period.toYear, limit: 8 }, signal),
    [windowIndex],
  );

  return (
    <section className="panel pi-section">
      <div className="panel-heading">
        <div>
          <h2><Timer size={18} /> CLB tuyển cầu thủ trẻ hay cầu thủ già?</h2>
          <span>Tuổi lúc bắt đầu thi đấu cho CLB gợi ý CLB dựa vào cầu thủ trẻ hay cầu thủ đã có kinh nghiệm.</span>
        </div>
        <div className="pi-segments" role="group" aria-label="Giai đoạn">
          {WINDOWS.map((item, index) => (
            <button
              type="button"
              key={item.label}
              className={index === windowIndex ? "active" : ""}
              onClick={() => setWindowIndex(index)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
      {state.status === "loading" && <LoadingBlock label="Đang tính tuổi tuyển quân..." />}
      {state.status === "error" && <ErrorBlock message={state.message} />}
      {state.status === "ready" && (state.data.youngest_clubs.length === 0
        ? <EmptyBlock title="Chưa đủ dữ liệu" message="Không CLB nào đủ số cầu thủ có năm sinh trong giai đoạn này." />
        : (
          <>
            <p className="pi-headline">
              <Baby size={18} /> Trung vị toàn mạng: <strong>{formatAge(state.data.overall_median_age ?? 0)} tuổi</strong> khi bắt đầu một giai đoạn ở CLB
              ({state.data.signings_used} lượt, mọi CLB). Hai bảng dưới chỉ gồm CLB có ít nhất {state.data.min_signings} lượt.
            </p>
            <div className="pi-age-layout">
              <ClubAgeList title="Tuyển trẻ nhất" clubs={state.data.youngest_clubs} side="youngest" />
              <ClubAgeList title="Tuyển già nhất" clubs={state.data.oldest_clubs} side="oldest" />
            </div>
            <p className="pi-note">
              {state.data.method_note} Thanh ngang: khoảng tuổi của một nửa số cầu thủ ở giữa, vạch sáng là trung vị (trục {AGE_AXIS.min}–{AGE_AXIS.max} tuổi).
            </p>
          </>
        ))}
    </section>
  );
}
