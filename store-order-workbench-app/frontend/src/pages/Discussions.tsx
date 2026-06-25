import { useState } from "react";
import { MessagesSquare, Plus, Send } from "lucide-react";
import { useApi, postJson } from "../hooks/useApi";
import { useRole } from "../context/RoleContext";

interface Thread {
  thread_id: number; scope_type: string; scope_id: string; rec_id: string | null;
  department: string | null; store_segment: string | null; title: string | null;
  created_by: string; created_at: string; message_count: number;
}
interface Message {
  message_id: number; author: string; author_role: string; body: string; created_at: string;
}
interface ThreadDetail extends Thread { messages: Message[]; }

export default function Discussions() {
  const { role } = useRole();
  const { data: threads, loading, refetch } = useApi<Thread[]>("/api/discussions/threads");
  const [selected, setSelected] = useState<number | null>(null);
  const [detail, setDetail] = useState<ThreadDetail | null>(null);
  const [reply, setReply] = useState("");

  function openThread(id: number) {
    setSelected(id);
    fetch(`/api/discussions/threads/${id}`).then((r) => r.json()).then(setDetail);
  }

  async function newThread() {
    const title = window.prompt("Discussion title");
    if (!title) return;
    const scope_id = window.prompt("Scope (e.g. department name or store id)", "Produce") || "Produce";
    const first = window.prompt("First message", "") || "";
    await postJson("/api/discussions/threads", {
      scope_type: "department", scope_id, department: scope_id, title,
      first_message: first, author_role: role,
    });
    refetch();
  }

  async function send() {
    if (!reply.trim() || !selected) return;
    await postJson(`/api/discussions/threads/${selected}/messages`, { body: reply, author_role: role });
    setReply("");
    openThread(selected);
    refetch();
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <MessagesSquare className="w-6 h-6 text-primary-600" /> Peer Discussions
          </h1>
          <p className="text-sm text-gray-500">
            Hand off to peers without leaving the workbench. Captured as tribal knowledge for future recommendations.
          </p>
        </div>
        <button onClick={newThread}
          className="flex items-center gap-2 text-sm bg-primary-600 text-white px-4 py-2 rounded-lg font-medium">
          <Plus className="w-4 h-4" /> New thread
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        <div className="bg-white rounded-xl border border-gray-100 p-3 space-y-1">
          {loading && <div className="text-gray-400 text-sm p-2">Loading…</div>}
          {(threads || []).map((t) => (
            <button key={t.thread_id} onClick={() => openThread(t.thread_id)}
              className={`w-full text-left p-3 rounded-lg transition-colors ${
                selected === t.thread_id ? "bg-primary-50" : "hover:bg-gray-50"}`}>
              <div className="font-medium text-gray-900 text-sm">{t.title || "(untitled)"}</div>
              <div className="text-xs text-gray-400">
                {t.scope_type}: {t.scope_id} · {t.message_count} msgs
              </div>
            </button>
          ))}
          {(threads || []).length === 0 && !loading && (
            <div className="text-gray-400 text-sm p-2">No threads yet — start one.</div>)}
        </div>

        <div className="md:col-span-2 bg-white rounded-xl border border-gray-100 p-5 flex flex-col">
          {!detail ? (
            <div className="text-gray-400 text-sm">Select a thread to view the conversation.</div>
          ) : (
            <>
              <div className="font-semibold text-gray-900 mb-1">{detail.title}</div>
              <div className="text-xs text-gray-400 mb-4">
                {detail.scope_type}: {detail.scope_id}
                {detail.department ? ` · ${detail.department}` : ""}
              </div>
              <div className="flex-1 space-y-3 mb-4 max-h-96 overflow-y-auto">
                {detail.messages.map((m) => (
                  <div key={m.message_id} className="text-sm">
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-gray-900">{m.author}</span>
                      <span className="text-xs text-gray-400 capitalize">{m.author_role.replace("_", " ")}</span>
                    </div>
                    <div className="text-gray-700">{m.body}</div>
                  </div>
                ))}
              </div>
              <div className="flex gap-2 border-t border-gray-100 pt-3">
                <input value={reply} onChange={(e) => setReply(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && send()}
                  placeholder="Reply…" className="flex-1 text-sm border border-gray-200 rounded-lg px-3 py-2" />
                <button onClick={send} className="bg-primary-600 text-white px-4 rounded-lg">
                  <Send className="w-4 h-4" />
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
