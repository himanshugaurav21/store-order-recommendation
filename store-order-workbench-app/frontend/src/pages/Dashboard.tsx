import { Link } from "react-router-dom";
import {
  ClipboardCheck, Repeat, Gauge, AlertTriangle, Inbox, CheckCircle2, Pencil, Flame, Lightbulb,
} from "lucide-react";
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from "recharts";
import StatCard from "../components/StatCard";
import { ConfidenceBadge } from "../components/Badges";
import { useApi } from "../hooks/useApi";
import { useRole } from "../context/RoleContext";

export default function Dashboard() {
  const { role } = useRole();
  const { data, loading } = useApi<any>(`/api/dashboard?role=${role}`);
  if (loading) return <div className="text-gray-400">Loading dashboard…</div>;
  return role === "planner" ? <PlannerView data={data} /> : <ManagerView data={data} />;
}

/* ─────────────── Store Manager: action queue ─────────────── */
function ManagerView({ data }: { data: any }) {
  const s = data?.summary || {};
  const pending = data?.pending_by_department || [];
  const attention = data?.attention || [];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">My Order Queue</h1>
        <p className="text-sm text-gray-500">Store manager lens — what needs review and where to focus today.</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <StatCard label="Pending Review" value={(s.pending_review ?? 0).toLocaleString()} icon={Inbox} />
        <StatCard label="Low-Confidence Pending" value={(s.low_conf_pending ?? 0).toLocaleString()}
          sub="review these first" icon={AlertTriangle} color="red" />
        <StatCard label="High Stockout-Risk Pending" value={(s.high_stockout_pending ?? 0).toLocaleString()}
          icon={Flame} color="amber" />
        <StatCard label="Actioned" value={((Number(s.approved ?? 0)) + (Number(s.overridden ?? 0))).toLocaleString()}
          sub={`${s.approved ?? 0} approved · ${s.overridden ?? 0} overridden`} icon={CheckCircle2} color="green" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-gray-100 p-5">
          <h2 className="font-semibold text-gray-900 mb-4">Pending by Department</h2>
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={pending} layout="vertical" margin={{ left: 20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
              <XAxis type="number" tick={{ fontSize: 12 }} />
              <YAxis type="category" dataKey="department" tick={{ fontSize: 12 }} width={70} />
              <Tooltip />
              <Bar dataKey="pending_count" fill="#2563eb" radius={[0, 4, 4, 0]} name="Pending" />
            </BarChart>
          </ResponsiveContainer>
        </div>

        <div className="bg-white rounded-xl border border-gray-100 p-5">
          <h2 className="font-semibold text-gray-900 mb-1">Needs Attention</h2>
          <p className="text-xs text-gray-400 mb-3">Lowest-confidence, highest-risk pending items.</p>
          <div className="space-y-2">
            {attention.map((r: any) => (
              <Link key={r.rec_id} to={`/explainability/${r.rec_id}`}
                className="flex items-center justify-between p-2.5 rounded-lg hover:bg-gray-50 border border-gray-50">
                <div className="min-w-0">
                  <div className="text-sm font-medium text-gray-900 truncate">{r.sku_name}</div>
                  <div className="text-xs text-gray-400 truncate">{r.store_name} · {r.department}</div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <ConfidenceBadge tier={r.confidence_tier} score={Number(r.confidence_score)} />
                  <Lightbulb className="w-4 h-4 text-amber-500" />
                </div>
              </Link>
            ))}
            {attention.length === 0 && <div className="text-sm text-gray-400">Nothing pending — queue clear.</div>}
          </div>
        </div>
      </div>
      <Link to="/workbench" className="inline-flex items-center gap-2 text-sm font-medium text-primary-700">
        <ClipboardCheck className="w-4 h-4" /> Go to the Order Workbench →
      </Link>
    </div>
  );
}

/* ─────────────── Planning & Enablement: diagnostics ─────────────── */
function PlannerView({ data }: { data: any }) {
  const s = data?.summary || {};
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Recommendation Diagnostics</h1>
        <p className="text-sm text-gray-500">Planning &amp; enablement lens — override behavior and model health across stores.</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <StatCard label="Recommendations" value={(Number(s.total_recommendations ?? 0)).toLocaleString()} icon={ClipboardCheck} />
        <StatCard label="Override Rate" value={`${s.override_rate_pct ?? 0}%`}
          sub={`${(Number(s.override_count ?? 0)).toLocaleString()} overridden`} icon={Repeat} color="amber" />
        <StatCard label="Avg Confidence" value={`${(Number(s.avg_confidence ?? 0) * 100).toFixed(0)}%`}
          sub={`avg forecast variance ${s.avg_forecast_variance ?? 0}`} icon={Gauge} color="green" />
        <StatCard label="Low-Confidence Approvals" value={(Number(s.low_conf_approvals ?? 0)).toLocaleString()}
          sub="approved despite low confidence" icon={AlertTriangle} color="red" />
      </div>

      <div className="bg-white rounded-xl border border-gray-100 p-5">
        <h2 className="font-semibold text-gray-900 mb-4">Override Rate by Department</h2>
        <ResponsiveContainer width="100%" height={280}>
          <BarChart data={data?.override_by_department || []}>
            <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
            <XAxis dataKey="department" tick={{ fontSize: 12 }} />
            <YAxis tick={{ fontSize: 12 }} unit="%" />
            <Tooltip />
            <Bar dataKey="override_rate_pct" fill="#2563eb" radius={[4, 4, 0, 0]} name="Override Rate %" />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="bg-white rounded-xl border border-gray-100 p-5">
        <h2 className="font-semibold text-gray-900 mb-4">Top Override Stores</h2>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-400 border-b border-gray-100">
              <th className="py-2 font-medium">Store</th>
              <th className="py-2 font-medium">Department</th>
              <th className="py-2 font-medium text-right">Override Rate</th>
              <th className="py-2 font-medium text-right">Avg Adjustment Δ</th>
            </tr>
          </thead>
          <tbody>
            {(data?.top_override_stores || []).map((r: any, i: number) => (
              <tr key={i} className="border-b border-gray-50">
                <td className="py-2 text-gray-900">{r.store_name}</td>
                <td className="py-2 text-gray-600">{r.department}</td>
                <td className="py-2 text-right font-semibold text-amber-600">{r.override_rate_pct}%</td>
                <td className="py-2 text-right text-gray-700">{r.avg_adjustment_delta}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
