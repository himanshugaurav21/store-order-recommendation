import { useState, useEffect } from "react";
import { useParams } from "react-router-dom";
import { Lightbulb, TrendingUp, Boxes, Gauge, BookOpen, Sparkles } from "lucide-react";

interface ExplainData {
  rec_id: string; store_name: string; sku_name: string; department: string;
  recommended_qty: number; forecast_units: number; on_hand_units: number;
  days_of_supply: number; confidence_score: number; confidence_tier: string;
  forecast_variance: number; recent_sell_through: number; velocity_trend: number;
  stockout_events_60d: number; stockout_risk_score: number;
  drivers_json: string; explanation_summary: string;
  override_context?: {
    was_overridden: boolean; manager_adjustment_delta: number;
    override_reason_code: string; approval_status: string;
    approved_despite_low_confidence: boolean;
  };
}

interface AgentResult {
  recommendation: { recommended_qty: number; confidence: number; stockout_risk: string; delta_vs_system: number };
  llm_analysis: {
    explanation: string;
    key_drivers: { driver: string; impact: string; detail: string }[];
    risk_flags: string[];
    tribal_context_used: string;
    suggested_action: string;
  };
  tribal_knowledge: { source_type: string; content: string; store_name: string; department: string }[];
}

export default function Explainability() {
  const { recId } = useParams();
  const [input, setInput] = useState(recId || "");
  const [active, setActive] = useState(recId || "");
  const [explain, setExplain] = useState<ExplainData | null>(null);
  const [agent, setAgent] = useState<AgentResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (recId) { setActive(recId); setInput(recId); return; }
    // Opened from the nav with no rec id — auto-load the first pending recommendation
    // so the page always shows a real explanation instead of an empty prompt.
    if (!active) {
      fetch("/api/recommendations?status=pending&limit=1")
        .then((r) => (r.ok ? r.json() : []))
        .then((rows) => {
          if (Array.isArray(rows) && rows.length) {
            setActive(rows[0].rec_id); setInput(rows[0].rec_id);
          }
        })
        .catch(() => {});
    }
  }, [recId]);

  useEffect(() => {
    if (!active) return;
    setLoading(true); setError(null); setExplain(null); setAgent(null);
    fetch(`/api/recommendations/${active}/explain`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then(setExplain)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    fetch(`/api/agent/analyze/${active}`, { method: "POST" })
      .then((r) => r.ok ? r.json() : null)
      .then(setAgent)
      .catch(() => {});
  }, [active]);

  let drivers: Record<string, any> = {};
  try {
    if (explain?.drivers_json) drivers = JSON.parse(explain.drivers_json);
  } catch {
    drivers = {};
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Lightbulb className="w-6 h-6 text-amber-500" /> Recommendation Explainability
          </h1>
          <p className="text-sm text-gray-500">
            The decision path behind a recommendation — kept separate from the approval workflow.
          </p>
        </div>
        <div className="flex gap-2">
          <input value={input} onChange={(e) => setInput(e.target.value)}
            placeholder="REC-0000001" className="text-sm border border-gray-200 rounded-lg px-3 py-1.5 w-44" />
          <button onClick={() => setActive(input.trim())}
            className="text-sm bg-primary-600 text-white px-4 py-1.5 rounded-lg font-medium">Explain</button>
        </div>
      </div>

      {!active && <div className="text-gray-400">Enter a recommendation ID (or open one from the Workbench).</div>}
      {loading && <div className="text-gray-400">Loading explainability…</div>}
      {error && <div className="text-red-600 text-sm">Could not load {active}: {error}</div>}

      {explain && (
        <>
          <div className="bg-white rounded-xl border border-gray-100 p-5">
            <div className="text-sm text-gray-400 uppercase tracking-wider font-semibold mb-1">Summary</div>
            <div className="text-lg font-semibold text-gray-900">{explain.sku_name} · {explain.store_name}</div>
            <p className="text-gray-600 mt-2">{explain.explanation_summary}</p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <Section icon={TrendingUp} title="Key Drivers">
              <DriverRow label="Forecast over lead time" value={`${drivers.forecast_units ?? explain.forecast_units} units`} />
              <DriverRow label="On hand" value={`${explain.on_hand_units} units (${explain.days_of_supply}d supply)`} />
              <DriverRow label="Base daily velocity" value={`${drivers.base_daily_velocity ?? "—"}`} />
              <DriverRow label="Promo uplift" value={`${((drivers.promo_uplift_pct ?? 0) * 100).toFixed(0)}%`} />
              <DriverRow label="Local-event uplift" value={`${((drivers.event_uplift_pct ?? 0) * 100).toFixed(0)}%`} />
            </Section>

            <Section icon={Gauge} title="Confidence & Risk Signals">
              <DriverRow label="Confidence" value={`${explain.confidence_tier} · ${(explain.confidence_score * 100).toFixed(0)}%`} />
              <DriverRow label="Forecast variance" value={`${explain.forecast_variance}`} />
              <DriverRow label="Recent sell-through" value={`${(explain.recent_sell_through * 100).toFixed(0)}%`} />
              <DriverRow label="Velocity trend" value={`${explain.velocity_trend}`} />
              <DriverRow label="Stockout risk" value={`${(explain.stockout_risk_score * 100).toFixed(0)}% (${explain.stockout_events_60d} in 60d)`} />
            </Section>
          </div>

          {explain.override_context && (
            <Section icon={Boxes} title="Recent Override Behavior">
              <DriverRow label="Overridden" value={explain.override_context.was_overridden ? "Yes" : "No"} />
              <DriverRow label="Manager adjustment Δ" value={`${explain.override_context.manager_adjustment_delta}`} />
              <DriverRow label="Reason" value={explain.override_context.override_reason_code || "—"} />
              <DriverRow label="Status" value={explain.override_context.approval_status || "—"} />
              {explain.override_context.approved_despite_low_confidence && (
                <div className="text-xs text-red-600 mt-2 font-medium">⚠ Approved despite low confidence</div>)}
            </Section>
          )}

          {agent && (
            <div className="bg-gradient-to-br from-primary-50 to-white rounded-xl border border-primary-100 p-5">
              <div className="flex items-center gap-2 text-primary-700 font-semibold mb-3">
                <Sparkles className="w-5 h-5" /> Agent Reasoning
              </div>
              <p className="text-gray-700">{agent.llm_analysis?.explanation}</p>
              {agent.llm_analysis?.key_drivers?.length > 0 && (
                <div className="mt-3 space-y-1">
                  {agent.llm_analysis.key_drivers.map((d, i) => (
                    <div key={i} className="text-sm text-gray-600">
                      <span className="font-medium text-gray-800">{d.driver}</span>
                      <span className="text-xs text-gray-400"> ({d.impact})</span> — {d.detail}
                    </div>
                  ))}
                </div>
              )}
              <div className="mt-3 text-sm text-gray-500">
                Suggested action: <span className="font-semibold text-primary-700">{agent.llm_analysis?.suggested_action}</span>
              </div>
            </div>
          )}

          {agent?.tribal_knowledge && agent.tribal_knowledge.length > 0 && (
            <Section icon={BookOpen} title="Relevant Tribal Knowledge">
              {agent.tribal_knowledge.map((k, i) => (
                <div key={i} className="text-sm text-gray-600 border-l-2 border-amber-200 pl-3 py-1">
                  <span className="text-xs text-amber-600 font-semibold uppercase">{k.source_type}</span>
                  <div>{k.content}</div>
                </div>
              ))}
            </Section>
          )}
        </>
      )}
    </div>
  );
}

function Section({ icon: Icon, title, children }: { icon: any; title: string; children: React.ReactNode }) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 p-5">
      <div className="flex items-center gap-2 text-gray-900 font-semibold mb-3">
        <Icon className="w-5 h-5 text-gray-400" /> {title}
      </div>
      <div className="space-y-2">{children}</div>
    </div>
  );
}

function DriverRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between text-sm">
      <span className="text-gray-500">{label}</span>
      <span className="font-medium text-gray-900">{value}</span>
    </div>
  );
}
