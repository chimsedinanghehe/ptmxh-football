import {
  ChartLineUp,
  MagnifyingGlass,
  WarningCircle,
} from "@phosphor-icons/react";

export function LoadingBlock({ label = "Đang tải dữ liệu" }: { label?: string }) {
  return (
    <div className="state-panel" aria-live="polite" aria-busy="true">
      <div className="skeleton-line w-28" />
      <div className="skeleton-line w-56" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBlock({ message }: { message: string }) {
  return (
    <div className="state-panel state-panel-error" role="alert">
      <WarningCircle size={24} weight="duotone" />
      <strong>Không thể tải dữ liệu</strong>
      <span>{message}</span>
    </div>
  );
}

export function EmptyBlock({
  title,
  message,
}: {
  title: string;
  message: string;
}) {
  return (
    <div className="state-panel">
      <MagnifyingGlass size={24} weight="duotone" />
      <strong>{title}</strong>
      <span>{message}</span>
    </div>
  );
}

export function MetricPlaceholder({ label }: { label: string }) {
  return (
    <div className="metric-placeholder">
      <div>
        <span className="metric-label">{label}</span>
        <strong>Chưa tính</strong>
      </div>
      <ChartLineUp size={21} aria-hidden="true" />
    </div>
  );
}
