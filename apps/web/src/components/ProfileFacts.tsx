import { ArrowSquareOut } from "@phosphor-icons/react";
import type { EntityProfile } from "../types";

// "1981-11-25" → "25/11/1981", "2026-05" → "05/2026", "1901" → "1901".
function formatPartialDate(value: string): string {
  return value.split("-").reverse().join("/");
}

function facts(profile: EntityProfile): [string, string][] {
  const rows: [string, string | null][] = [
    ["Tên đầy đủ", profile.full_name],
    ["Ngày sinh", profile.birth_date && formatPartialDate(profile.birth_date)],
    ["Nơi sinh", profile.birth_place],
    ["Ngày mất", profile.death_date && formatPartialDate(profile.death_date)],
    ["Nơi mất", profile.death_place],
    ["Chiều cao", profile.height_cm === null ? null : `${profile.height_cm} cm`],
    ["Vị trí", profile.positions.join(", ") || null],
    ["Đội tuyển quốc gia", profile.nationality],
    ["Giải đấu", profile.league],
    ["Biệt danh", profile.nicknames.join("; ") || null],
    ["Thành lập", profile.founded && formatPartialDate(profile.founded)],
    ["Sân nhà", profile.ground],
    ["Sức chứa", profile.capacity === null ? null : profile.capacity.toLocaleString("vi-VN")],
  ];
  return rows.filter((row): row is [string, string] => Boolean(row[1]));
}

export function ProfileFacts({ profile }: { profile: EntityProfile }) {
  return (
    <section className="profile-facts" aria-label="Hồ sơ">
      <dl>
        {facts(profile).map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <a href={profile.source_url} target="_blank" rel="noreferrer">
        Theo infobox Wikipedia (bản sửa đổi đã thu thập) <ArrowSquareOut size={14} />
      </a>
    </section>
  );
}
