const relations: Record<string, string> = {
  PLAYED_FOR: "Từng thi đấu cho",
  MANAGED_CLUB: "Từng dẫn dắt",
  LOANED_TO: "Được cho mượn tới",
  TRANSFERRED_TO: "Chuyển đến",
  TEAMMATE_OF: "Đồng đội của",
  COACHED_PLAYER: "Từng huấn luyện",
  ASSISTANT_TO: "Trợ lý của",
  TACTICALLY_INFLUENCED_BY: "Chịu ảnh hưởng chiến thuật từ",
  REPRESENTED_BY: "Được đại diện bởi",
  BROKERED_TRANSFER: "Môi giới chuyển nhượng",
  CONFLICTED_WITH: "Có mâu thuẫn với",
  LEFT_CLUB_DUE_TO_CONFLICT: "Rời CLB do mâu thuẫn",
};

const roles: Record<string, string> = {
  player: "Cầu thủ",
  coach: "Huấn luyện viên",
  agent: "Người đại diện",
  club: "Câu lạc bộ",
};

export const relationLabel = (value: string) => relations[value] ?? value.replaceAll("_", " ");
export const roleLabel = (value: string) => roles[value] ?? value;
export const entityTypeLabel = (value: string) =>
  value === "Person" ? "Nhân vật" : value === "Club" ? "Câu lạc bộ" : value;
