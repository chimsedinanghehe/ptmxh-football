import { MagnifyingGlass, X } from "@phosphor-icons/react";
import { useEffect, useId, useState } from "react";
import { api } from "../api";
import type { EntitySummary } from "../types";
import { entityTypeLabel, roleLabel } from "../displayLabels";

type SearchBoxProps = {
  label: string;
  placeholder?: string;
  selected?: EntitySummary | null;
  onSelect: (entity: EntitySummary) => void;
  onClear?: () => void;
};

export function SearchBox({
  label,
  placeholder = "Nhập tên cầu thủ, HLV hoặc CLB",
  selected,
  onSelect,
  onClear,
}: SearchBoxProps) {
  const inputId = useId();
  const [query, setQuery] = useState(selected?.name ?? "");
  const [results, setResults] = useState<EntitySummary[]>([]);
  const [status, setStatus] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    setQuery(selected?.name ?? "");
  }, [selected]);

  useEffect(() => {
    if (selected?.name === query || query.trim().length < 2) {
      setResults([]);
      setStatus("idle");
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setStatus("loading");
      api
        .search(query, controller.signal)
        .then((response) => {
          setResults(response.results);
          setStatus("ready");
        })
        .catch((error: unknown) => {
          if (error instanceof DOMException && error.name === "AbortError") return;
          setResults([]);
          setStatus("error");
        });
    }, 220);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, selected]);

  const clear = () => {
    setQuery("");
    setResults([]);
    setStatus("idle");
    onClear?.();
  };

  return (
    <div className="search-control">
      <label htmlFor={inputId}>{label}</label>
      <div className="search-input-wrap">
        <MagnifyingGlass size={18} aria-hidden="true" />
        <input
          id={inputId}
          value={query}
          placeholder={placeholder}
          autoComplete="off"
          role="combobox"
          aria-expanded={focused && status !== "idle"}
          aria-controls={`${inputId}-results`}
          onFocus={() => setFocused(true)}
          onBlur={() => window.setTimeout(() => setFocused(false), 140)}
          onChange={(event) => {
            setQuery(event.target.value);
            if (selected) onClear?.();
          }}
        />
        {query && (
          <button type="button" className="icon-button" onClick={clear} aria-label="Xóa tìm kiếm">
            <X size={15} />
          </button>
        )}
      </div>
      {focused && query.trim().length >= 2 && status !== "idle" && (
        <div id={`${inputId}-results`} className="search-results" role="listbox">
          {status === "loading" ? (
            <div className="search-result-status">Đang tìm...</div>
          ) : status === "error" ? (
            <div className="search-result-status search-result-error">Không thể tải kết quả.</div>
          ) : results.length === 0 ? (
            <div className="search-result-status">Không tìm thấy thực thể phù hợp.</div>
          ) : (
            results.map((entity) => (
              <button
                type="button"
                role="option"
                aria-selected={selected?.entity_id === entity.entity_id}
                key={entity.entity_id}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  onSelect(entity);
                  setQuery(entity.name);
                  setResults([]);
                  setStatus("idle");
                }}
              >
                <span className="entity-mark">{entity.entity_type === "Club" ? "CLB" : "CN"}</span>
                <span>
                  <strong>{entity.name}</strong>
                  <small>{[entityTypeLabel(entity.entity_type), ...entity.roles.map(roleLabel)].join(" · ")}</small>
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
