import { useState } from "react";
import { Link } from "react-router-dom";
import { Check, Pencil, Lightbulb, Filter } from "lucide-react";
import { useApi, postJson } from "../hooks/useApi";
import { ConfidenceBadge, StatusBadge } from "../components/Badges";
import { useRole } from "../context/RoleContext";

interface Rec {
  rec_id: string; store_id: string; store_name: string; region: string;
  department: string; category: string; sku_id: string; sku_name: string;
  recommended_qty: number; override_qty: number | null; confidence_score: number;
  confidence_tier: string; stockout_risk_score: number; approval_status: string;
  explanation_summary: string; pilot_flag: boolean;
}

const DEPARTMENTS = ["", "Produce", "Dairy", "Beverage", "Bakery", "Snacks", "Frozen", "Deli"];

export default function Workbench() {
  const { role } = useRole();
  const [dept, setDept] = useState("");
  const [status, setStatus] = useState("pending");
  const [pilotOnly, setPilotOnly] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const qs = new URLSearchParams();
  if (dept) qs.set("department", dept);
  if (status) qs.set("status", status);
  if (pilotOnly) qs.set("pilot_only", "true");
  const { data, loading, refetch } = useApi<Rec[]>(`/api/recommendations?${qs.toString()}`);

  async function act(rec: Rec, action: "approve" | "override") {
    setBusy(rec.rec_id);
    try {
      let final_qty: number | undefined;
      let comment = "";
      if (action === "override") {
        const v = window.prompt(`Override quantity for ${rec.sku_name}`, String(rec.recommended_qty));
        if (v === null) { setBusy(null); return; }
        final_qty = parseInt(v, 10);
        comment = window.prompt("Reason / comment (captured as tribal knowledge)", "") || "";
      } else {
        comment = window.prompt("Approval note (optional)", "") || "";
      }
      await postJson(`/api/recommendations/${rec.rec_id}/${action}`, {
        final_qty, comment, reason_code: action === "override" ? "MANUAL_OVERRIDE" : null,
        actor_role: role,
      });
      refetch();
    } catch (e) {
      alert(`Action failed: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Order Workbench</h1>
        <p className="text-sm text-gray-500">Review, approve, or override store order recommendations.</p>
      </div>

      <div className="bg-white rounded-xl border border-gray-100 p-4 flex flex-wrap items-center gap-3">
        <Filter className="w-4 h-4 text-gray-400" />
        <select value={dept} onChange={(e) => setDept(e.target.value)}
          className="text-sm border border-gray-200 rounded-lg px-3 py-1.5">
          {DEPARTMENTS.map((d) => <option key={d} value={d}>{d || "All departments"}</option>)}
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value)}
          className="text-sm border border-gray-200 rounded-lg px-3 py-1.5">
          {["", "pending", "approved", "overridden"].map((s) =>
            <option key={s} value={s}>{s ? s[0].toUpperCase() + s.slice(1) : "All statuses"}</option>)}
        </select>
        <label className="text-sm text-gray-600 flex items-center gap-2">
          <input type="checkbox" checked={pilotOnly} onChange={(e) => setPilotOnly(e.target.checked)} />
          Pilot stores only
        </label>
      </div>

      {loading ? (
        <div className="text-gray-400">Loading recommendations…</div>
      ) : (
        <div className="bg-white rounded-xl border border-gray-100 overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-400">
              <tr className="text-left">
                <th className="py-2.5 px-4 font-medium">Store / SKU</th>
                <th className="py-2.5 px-4 font-medium">Dept</th>
                <th className="py-2.5 px-4 font-medium text-right">Rec Qty</th>
                <th className="py-2.5 px-4 font-medium">Confidence</th>
                <th className="py-2.5 px-4 font-medium">Status</th>
                <th className="py-2.5 px-4 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {(data || []).map((r) => (
                <tr key={r.rec_id} className="border-t border-gray-50 hover:bg-gray-50/50">
                  <td className="py-2.5 px-4">
                    <div className="font-medium text-gray-900">{r.sku_name}</div>
                    <div className="text-xs text-gray-400">
                      {r.store_name} · {r.sku_id}{" "}
                      {String(r.pilot_flag) === "true" && (
                        <span className="ml-1 text-primary-600 font-semibold">PILOT</span>)}
                    </div>
                    <div className="text-[11px] font-mono text-primary-700 mt-0.5">{r.rec_id}</div>
                  </td>
                  <td className="py-2.5 px-4 text-gray-600">{r.department}</td>
                  <td className="py-2.5 px-4 text-right font-semibold text-gray-900">
                    {r.override_qty ?? r.recommended_qty}
                    {r.override_qty != null && (
                      <span className="text-xs text-gray-400 line-through ml-1">{r.recommended_qty}</span>)}
                  </td>
                  <td className="py-2.5 px-4">
                    <ConfidenceBadge tier={r.confidence_tier} score={r.confidence_score} />
                  </td>
                  <td className="py-2.5 px-4"><StatusBadge status={r.approval_status} /></td>
                  <td className="py-2.5 px-4">
                    <div className="flex items-center justify-end gap-1.5">
                      <Link to={`/explainability/${r.rec_id}`} title="Why this recommendation?"
                        className="p-1.5 rounded-lg text-amber-600 hover:bg-amber-50">
                        <Lightbulb className="w-4 h-4" />
                      </Link>
                      <button disabled={busy === r.rec_id} onClick={() => act(r, "override")}
                        title="Override" className="p-1.5 rounded-lg text-blue-600 hover:bg-blue-50">
                        <Pencil className="w-4 h-4" />
                      </button>
                      <button disabled={busy === r.rec_id} onClick={() => act(r, "approve")}
                        title="Approve" className="p-1.5 rounded-lg text-green-600 hover:bg-green-50">
                        <Check className="w-4 h-4" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {(data || []).length === 0 && (
                <tr><td colSpan={6} className="py-8 text-center text-gray-400">
                  No recommendations match these filters.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
