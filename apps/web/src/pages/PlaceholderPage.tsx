import { Brain, Database, Sparkle } from "@phosphor-icons/react";

export function PlaceholderPage() {
  return (
    <div className="page-stack">
      <header className="page-header">
        <div>
          <span className="eyebrow">AI Insights</span>
          <h1>GraphRAG chưa được kết nối</h1>
          <p>Màn hình được giữ chỗ để sau này trình bày insight có dẫn chứng.</p>
        </div>
      </header>
      <section className="placeholder-stage panel">
        <div className="placeholder-orbit" aria-hidden="true">
          <Brain size={34} weight="duotone" />
        </div>
        <span className="section-kicker">Planned module</span>
        <h2>Hỏi đáp trên graph và evidence</h2>
        <p>
          Phần này chỉ mở khi có pipeline tạo context, chính sách trích dẫn và bộ đánh giá.
          Hiện tại giao diện không tạo dữ liệu giả.
        </p>
        <div className="placeholder-steps">
          <span><Database size={17} /> Context từ Parquet và graph</span>
          <span><Sparkle size={17} /> Câu trả lời kèm evidence</span>
        </div>
      </section>
    </div>
  );
}
