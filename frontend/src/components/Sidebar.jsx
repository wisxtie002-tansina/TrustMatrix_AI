import { useEffect, useRef } from "react";
import { NavLink } from "react-router-dom";
import {
  AlignLeft,
  BookOpen,
  FileText,
  History,
  LayoutDashboard,
  PlusCircle,
  QrCode,
  ScanBarcode,
  ScanEye,
  Settings,
  ShieldCheck,
  X,
} from "lucide-react";

export const NAVIGATION_ITEMS = [
  {
    section: "Overview",
    items: [
      { label: "Dashboard", path: "/dashboard", icon: LayoutDashboard },
      { label: "New Analysis", path: "/analysis/new", icon: PlusCircle },
    ],
  },
  {
    section: "Forensic Modules",
    items: [
      { label: "Document Analysis", path: "/analysis/document", icon: FileText },
      { label: "Text Analysis", path: "/analysis/text", icon: AlignLeft },
      { label: "Image Forensics", path: "/analysis/image", icon: ScanEye },
      { label: "QR Scanner", path: "/tools/qr", icon: QrCode },
      { label: "Barcode Scanner", path: "/tools/barcode", icon: ScanBarcode },
    ],
  },
  {
    section: "Intelligence",
    items: [
      { label: "Knowledge Base", path: "/knowledge", icon: BookOpen },
    ],
  },
  {
    section: "System",
    items: [
      { label: "Scan History", path: "/history", icon: History },
      { label: "Settings", path: "/settings", icon: Settings },
    ],
  },
];

function SidebarContent({ onNavigate, onCloseMobile }) {
  return (
    <div className="flex h-full flex-col bg-tm-sidebar text-tm-text">
      <div className="flex h-16 shrink-0 items-center justify-between border-b border-tm-border px-5">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-tm-purple/15 border border-tm-purple/40 text-tm-purple-light">
            <ShieldCheck aria-hidden="true" className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <span className="block truncate text-sm font-semibold tracking-tight text-tm-text">
              TrustMatrix AI
            </span>
            <span className="block truncate text-[11px] text-tm-muted">
              Fraud Intelligence
            </span>
          </div>
        </div>

        {onCloseMobile && (
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-tm-border bg-tm-elevated text-tm-muted transition hover:text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
          >
            <X aria-hidden="true" className="h-4 w-4" />
          </button>
        )}
      </div>

      <nav
        aria-label="Sidebar navigation"
        className="flex-1 overflow-y-auto px-3 py-4 space-y-5"
      >
        {NAVIGATION_ITEMS.map((group) => (
          <div key={group.section}>
            <p className="px-3 mb-2 text-[11px] font-semibold uppercase tracking-wider text-tm-muted/80">
              {group.section}
            </p>
            <ul className="space-y-1">
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <li key={item.path}>
                    <NavLink
                      to={item.path}
                      onClick={onNavigate}
                      className={({ isActive }) =>
                        `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${
                          isActive
                            ? "bg-tm-purple/15 text-tm-text border border-tm-purple/35"
                            : "text-tm-muted border border-transparent hover:bg-tm-elevated hover:text-tm-text"
                        }`
                      }
                    >
                      <Icon aria-hidden="true" className="h-4 w-4 shrink-0" />
                      <span className="truncate">{item.label}</span>
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <div className="shrink-0 border-t border-tm-border p-4">
        <div className="rounded-lg border border-tm-border bg-tm-card px-3 py-2.5">
          <p className="text-xs font-medium text-tm-text">Phase 3 UI Shell</p>
          <p className="mt-0.5 text-[11px] leading-snug text-tm-muted">
            Evidence-based digital trust &amp; forensic platform
          </p>
        </div>
      </div>
    </div>
  );
}

export default function Sidebar({ mobileOpen, onCloseMobile }) {
  const dialogRef = useRef(null);
  const sheetRef = useRef(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (mobileOpen) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [mobileOpen]);

  const handleBackdropClick = (event) => {
    if (sheetRef.current && !sheetRef.current.contains(event.target)) {
      onCloseMobile();
    }
  };

  return (
    <>
      <aside className="hidden lg:flex lg:w-64 lg:shrink-0 lg:sticky lg:top-0 lg:h-svh border-r border-tm-border bg-tm-sidebar">
        <div className="w-full">
          <SidebarContent />
        </div>
      </aside>

      <dialog
        id="tm-mobile-drawer"
        ref={dialogRef}
        aria-label="Mobile navigation menu"
        onClose={onCloseMobile}
        onClick={handleBackdropClick}
        className="tm-mobile-drawer lg:hidden"
      >
        <div
          ref={sheetRef}
          className="h-svh w-[min(18rem,82vw)] border-r border-tm-border bg-tm-sidebar shadow-2xl"
        >
          <SidebarContent
            onNavigate={onCloseMobile}
            onCloseMobile={onCloseMobile}
          />
        </div>
      </dialog>
    </>
  );
}
