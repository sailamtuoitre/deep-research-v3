const statuses: Record<string, string> = {
  created: "Mới tạo",
  pending_a1: "Chờ duyệt A1",
  ready_for_search: "Sẵn sàng tìm kiếm",
  plan_revision_requested: "Cần sửa kế hoạch",
  searching: "Đang tìm kiếm",
  cancelled: "Đã hủy",
};

export const stages = [
  "Planning", "A1", "Search", "Screening", "Reading", "Gap Check", "A2", "Synthesis", "Report",
];

export function statusLabel(status: string) {
  return statuses[status] ?? status;
}
