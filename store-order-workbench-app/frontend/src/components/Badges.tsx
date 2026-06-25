const tierColors: Record<string, { bg: string; text: string; dot: string }> = {
  HIGH: { bg: "bg-green-50", text: "text-green-700", dot: "bg-green-500" },
  MEDIUM: { bg: "bg-amber-50", text: "text-amber-700", dot: "bg-amber-500" },
  LOW: { bg: "bg-red-50", text: "text-red-700", dot: "bg-red-500" },
};

export function ConfidenceBadge({ tier, score }: { tier: string; score?: number }) {
  const c = tierColors[tier] || tierColors.MEDIUM;
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold ${c.bg} ${c.text}`}>
      <span className={`w-2 h-2 rounded-full ${c.dot}`} />
      {tier}{score !== undefined ? ` · ${(score * 100).toFixed(0)}%` : ""}
    </span>
  );
}

const statusColors: Record<string, { bg: string; text: string }> = {
  pending: { bg: "bg-slate-100", text: "text-slate-700" },
  approved: { bg: "bg-green-100", text: "text-green-700" },
  overridden: { bg: "bg-blue-100", text: "text-blue-700" },
  rejected: { bg: "bg-red-100", text: "text-red-700" },
};

export function StatusBadge({ status }: { status: string }) {
  const c = statusColors[status] || statusColors.pending;
  return (
    <span className={`inline-flex px-2.5 py-1 rounded-full text-xs font-semibold capitalize ${c.bg} ${c.text}`}>
      {status}
    </span>
  );
}
