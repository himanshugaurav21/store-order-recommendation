import { Routes, Route, NavLink } from "react-router-dom";
import { LayoutDashboard, ClipboardCheck, Lightbulb, MessagesSquare, Store } from "lucide-react";
import Dashboard from "./pages/Dashboard";
import Workbench from "./pages/Workbench";
import Explainability from "./pages/Explainability";
import Discussions from "./pages/Discussions";
import { RoleProvider, useRole } from "./context/RoleContext";

const navItems = [
  { to: "/", icon: LayoutDashboard, label: "Dashboard", end: true },
  { to: "/workbench", icon: ClipboardCheck, label: "Order Workbench" },
  { to: "/explainability", icon: Lightbulb, label: "Explainability" },
  { to: "/discussions", icon: MessagesSquare, label: "Discussions" },
];

function RoleToggle() {
  const { role, setRole } = useRole();
  return (
    <div className="flex bg-white/10 rounded-lg p-1 text-xs">
      <button
        onClick={() => setRole("store_manager")}
        className={`px-2.5 py-1.5 rounded-md font-medium transition-colors ${
          role === "store_manager" ? "bg-white text-primary-700" : "text-white/70"
        }`}
      >
        Store Manager
      </button>
      <button
        onClick={() => setRole("planner")}
        className={`px-2.5 py-1.5 rounded-md font-medium transition-colors ${
          role === "planner" ? "bg-white text-primary-700" : "text-white/70"
        }`}
      >
        Planning &amp; Enablement
      </button>
    </div>
  );
}

export default function App() {
  return (
    <RoleProvider>
      <div className="flex min-h-screen">
        <aside className="w-64 bg-primary-900 text-white flex flex-col fixed h-full">
          <div className="p-5 border-b border-white/10 flex items-center gap-3">
            <div className="bg-white/10 rounded-lg p-2">
              <Store className="w-5 h-5" />
            </div>
            <div>
              <div className="font-bold text-lg leading-tight">Store Order</div>
              <div className="text-xs text-white/60">Workbench</div>
            </div>
          </div>
          <nav className="flex-1 p-3 space-y-1">
            {navItems.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                    isActive ? "bg-white/15 text-white" : "text-white/60 hover:text-white hover:bg-white/5"
                  }`
                }
              >
                <item.icon className="w-5 h-5" />
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="p-4 border-t border-white/10 space-y-3">
            <RoleToggle />
            <div className="text-xs text-white/30">Powered by Databricks</div>
          </div>
        </aside>

        <main className="flex-1 ml-64 p-6 min-h-screen">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/workbench" element={<Workbench />} />
            <Route path="/explainability" element={<Explainability />} />
            <Route path="/explainability/:recId" element={<Explainability />} />
            <Route path="/discussions" element={<Discussions />} />
          </Routes>
        </main>
      </div>
    </RoleProvider>
  );
}
