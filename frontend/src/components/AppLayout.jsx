import { useCallback, useEffect, useState } from "react";
import { Outlet } from "react-router-dom";
import Navbar from "./Navbar.jsx";
import Sidebar from "./Sidebar.jsx";
import { getHealth } from "../services/api.js";

export default function AppLayout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [healthState, setHealthState] = useState({
    backend: "checking",
    database: "checking",
    application: "TrustMatrix AI",
    version: "—",
    error: null,
    lastChecked: null,
    isChecking: true,
  });

  const refreshHealth = useCallback(async () => {
    setHealthState((prev) => ({
      ...prev,
      isChecking: true,
      error: null,
    }));

    const result = await getHealth();

    if (result.reachable) {
      const dbConnected = result.data?.database === "connected";
      setHealthState({
        backend: "connected",
        database: dbConnected ? "connected" : "disconnected",
        application: result.data?.application || "TrustMatrix AI",
        version: result.data?.version || "0.2.0",
        error: dbConnected ? null : result.error,
        lastChecked: new Date().toLocaleTimeString(),
        isChecking: false,
      });
    } else {
      setHealthState({
        backend: "disconnected",
        database: "disconnected",
        application: "TrustMatrix AI",
        version: "—",
        error: result.error,
        lastChecked: new Date().toLocaleTimeString(),
        isChecking: false,
      });
    }
  }, []);

  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  return (
    <div className="min-h-svh flex bg-tm-bg text-tm-text">
      <Sidebar
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Navbar
          mobileOpen={mobileOpen}
          onOpenMobile={() => setMobileOpen(true)}
          healthState={healthState}
          onRefreshHealth={refreshHealth}
        />

        <main className="flex-1 min-w-0 px-4 py-6 sm:px-6 lg:px-8">
          <div className="mx-auto w-full max-w-7xl min-w-0">
            <Outlet context={{ healthState, refreshHealth }} />
          </div>
        </main>
      </div>
    </div>
  );
}
