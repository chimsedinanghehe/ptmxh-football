import { CheckCircle, Database, ShieldCheck, WarningCircle } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/States";
import type { QualityEvaluationResponse } from "../types";

const percent = (value: number | null | undefined) =>
  value == null ? "Chưa đánh giá" : `${(value * 100).toFixed(2)}%`;

export function QualityPage() {
  const [data, setData] = useState<QualityEvaluationResponse | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api.quality(controller.signal)
      .then(setData)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Không thể tải báo cáo chất lượng");
      });
    return () => controller.abort();
  }, []);

  if (error) return <ErrorBlock message={error} />;
  if (!data) return <LoadingBlock label="Đang kiểm tra chất lượng snapshot" />;
  const schema = data.schema_quality;
  const relation = data.manual_metrics?.relation_extraction;

  return (
    <div className="page-stack quality-page">
      <header className="page-header">
        <div>
          <span className="eyebrow">Quality Evaluation</span>
          <h1>Đánh giá chất lượng đồ thị</h1>
          <p>Snapshot {data.snapshot_id} · tách biệt kiểm tra tự động và đánh giá gold set.</p>
        </div>
        <div className={`quality-status ${schema.valid ? "ready" : "warning"}`}>
          {schema.valid ? <CheckCircle size={20} weight="fill" /> : <WarningCircle size={20} />}
          {schema.valid ? "Schema hợp lệ" : "Có vi phạm schema"}
        </div>
      </header>

      <section className="quality-grid">
        <article><ShieldCheck size={22} /><span>Schema compliance</span><strong>{percent(schema.schema_compliance_rate)}</strong><small>{schema.invalid_edges} cạnh vi phạm</small></article>
        <article><Database size={22} /><span>Class assignment</span><strong>{percent(schema.class_assignment_rate)}</strong><small>{schema.entities.toLocaleString("vi-VN")} thực thể</small></article>
        <article><CheckCircle size={22} /><span>Evidence coverage</span><strong>{percent(schema.evidence_coverage_rate)}</strong><small>{schema.evidence.toLocaleString("vi-VN")} evidence</small></article>
        <article><WarningCircle size={22} /><span>Repeated SPO rows</span><strong>{schema.repeated_spo_rows.toLocaleString("vi-VN")}</strong><small>Cần kiểm tra temporal/evidence</small></article>
      </section>

      <section className="quality-layout">
        <article className="panel quality-panel">
          <div className="panel-heading"><div><span className="section-kicker">Automatic validation</span><h2>Kiểm tra cấu trúc</h2></div></div>
          <dl className="quality-details">
            <div><dt>Node</dt><dd>{schema.entities.toLocaleString("vi-VN")}</dd></div>
            <div><dt>Edge</dt><dd>{schema.relations.toLocaleString("vi-VN")}</dd></div>
            <div><dt>Unique SPO</dt><dd>{schema.unique_spo_triples.toLocaleString("vi-VN")}</dd></div>
            <div><dt>Wikidata ID trùng</dt><dd>{schema.duplicate_wikidata_entities}</dd></div>
          </dl>
          {Object.keys(schema.violations_by_reason).length > 0 ? (
            <div className="violation-list">{Object.entries(schema.violations_by_reason).map(([reason, count]) => <span key={reason}>{reason}<strong>{count}</strong></span>)}</div>
          ) : <p className="quality-ok"><CheckCircle size={18} /> Không phát hiện orphan, sai domain/range, self-loop hoặc thiếu evidence.</p>}
          <p className="quality-note">{schema.repeated_spo_note}</p>
        </article>

        <article className="panel quality-panel">
          <div className="panel-heading"><div><span className="section-kicker">Human gold set</span><h2>Độ chính xác trích xuất</h2></div></div>
          {relation ? (
            <>
              <div className="quality-score-row"><span>Precision<strong>{percent(relation.micro_precision)}</strong></span><span>Recall<strong>{percent(relation.micro_recall)}</strong></span><span>F1<strong>{percent(relation.micro_f1)}</strong></span></div>
              <p className="quality-note">Gold: {relation.gold_triples} · Prediction: {relation.predicted_triples} · TP {relation.tp} · FP {relation.fp} · FN {relation.fn}</p>
            </>
          ) : (
            <div className="quality-missing">
              <WarningCircle size={24} />
              <strong>Chưa có gold set được gán nhãn</strong>
              <p>Precision, recall và F1 chưa được công bố. Hãy chạy lệnh <code>evaluate metrics</code> sau khi hoàn thành gold set thật.</p>
            </div>
          )}
        </article>
      </section>
    </div>
  );
}
