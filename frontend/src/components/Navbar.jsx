import { Link, useLocation } from "react-router-dom";
import { ChevronRight, Menu, RefreshCw, Terminal } from "lucide-react";
import StatusBadge from "./StatusBadge.jsx";

const ROUTE_TITLES = {
  "/dashboard": { section: "Overview", title: "Dashboard" },
  "/analysis/new": { section: "Analysis", title: "New Analysis" },
  "/analysis/document": { section: "Forensic Modules", title: "Document Analysis" },
  "/analysis/text": { section: "Forensic Modules", title: "Text Analysis" },
  "/analysis/image": { section: "Forensic Modules", title: "Image Forensics" },
  "/tools/qr": { section: "Security Tools", title: "QR Scanner" },
  "/tools/barcode": { section: "Security Tools", title: "Barcode Scanner" },
  "/history": { section: "Records", title: "Scan History" },
  "/settings": { section: "System", title: "Settings" },
};

function resolveBreadcrumb(pathname) {
  if (ROUTE_TITLES[pathname]) {
    return ROUTE_TITLES[pathname];
  }
  if (pathname.startsWith("/history/")) {
    return { section: "Scan History", title: "Scan Details", parentPath: "/history" };
  }
  return { section: "Navigation", title: "Page Not Found" };
}

export default function Navbar({
  mobileOpen,
  onOpenMobile,
  healthState,
  onRefreshHealth,
}) {
  const { pathname } = useLocation();
  const crumb = resolveBreadcrumb(pathname);

  const systemHealthy =
    healthState.backend === "connected" && healthState.database === "connected";
  const isChecking = healthState.isChecking;

  let badgeStatus = "disconnected";
  let badgeLabel = "API Offline";

  if (isChecking) {
    badgeStatus = "checking";
    badgeLabel = "Checking System";
  } else if (systemHealthy) {
    badgeStatus = "connected";
    badgeLabel = "API & DB Connected";
  } else if (healthState.backend === "connected") {
    badgeStatus = "disconnected";
    badgeLabel = "DB Disconnected";
  }

  return (
    <header className="sticky top-0 z-20 flex h-16 shrink-0 items-center justify-between gap-3 border-b border-tm-border bg-tm-bg/95 backdrop-blur px-4 sm:px-6">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onOpenMobile}
          aria-label="Open navigation menu"
          aria-expanded={mobileOpen}
          aria-controls="tm-mobile-drawer"
          className="inline-flex lg:hidden h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-tm-border bg-tm-card text-tm-text transition hover:bg-tm-elevated focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
        >
          <Menu aria-hidden="true" className="h-4 w-4" />
        </button>

        <nav
          aria-label="Breadcrumb"
          className="flex items-center gap-1.5 text-sm min-w-0"
        >
          {crumb.parentPath ? (
            <Link
              to={crumb.parentPath}
              className="hidden sm:inline text-tm-muted hover:text-tm-text transition truncate"
            >
              {crumb.section}
            </Link>
          ) : (
            <span className="hidden sm:inline text-tm-muted truncate">
              {crumb.section}
            </span>
          )}
          <ChevronRight
            aria-hidden="true"
            className="hidden sm:inline h-3.5 w-3.5 shrink-0 text-tm-muted/60"
          />
          <span className="font-semibold text-tm-text truncate">
            {crumb.title}
          </span>
        </nav>
      </div>

      <div className="flex items-center gap-2.5 shrink-0">
        <div className="flex items-center gap-1.5">
          <StatusBadge status={badgeStatus} label={badgeLabel} />
          <button
            type="button"
            onClick={onRefreshHealth}
            disabled={isChecking}
            aria-label="Refresh backend connection status"
            title="Refresh connection status"
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-tm-border bg-tm-card text-tm-muted transition hover:bg-tm-elevated hover:text-tm-text disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
          >
            <RefreshCw
              aria-hidden="true"
              className={`h-3.5 w-3.5 ${isChecking ? "animate-spin" : ""}`}
            />
          </button>
        </div>

        <div className="hidden md:flex items-center gap-2 rounded-lg border border-tm-border bg-tm-card px-2.5 py-1 text-xs text-tm-muted">
          <Terminal aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
          <span>Local Workspace</span>
        </div>
      </div>
    </header>
  );
}
