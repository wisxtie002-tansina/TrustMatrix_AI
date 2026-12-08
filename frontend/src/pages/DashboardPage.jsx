import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlignLeft,
  ArrowRight,
  BarChart3,
  FileText,
  History,
  Layers,
  PlusCircle,
  QrCode,
  RefreshCw,
  ScanBarcode,
  ScanEye,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import EmptyState from "../components/EmptyState.jsx";
import ErrorMessage from "../components/ErrorMessage.jsx";
import LoadingState from "../components/LoadingState.jsx";
import PageHeader from "../components/PageHeader.jsx";
import RiskBadge from "../components/RiskBadge.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatCard from "../components/StatCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { getDashboardSummary } from "../services/api.js";

const QUICK_ACTIONS = [
  {
    label: "Document Analysis",
    description: "PDF, DOCX & scanned documents",
    path: "/analysis/document",
    icon: FileText,
  },
  {
    label: "Text Analysis",
    description: "Bangla & English AI writing indicators",
    path: "/analysis/text",
    icon: AlignLeft,
  },
  {
    label: "Image Forensics",
    description: "Manipulation & synthetic indicators",
    path: "/analysis/image",
    icon: ScanEye,
  },
  {
    label: "QR Scanner",
    description: "URL & phishing inspection",
    path: "/tools/qr",
    icon: QrCode,
  },
  {
    label: "Barcode Scanner",
    description: "Format & checksum verification",
    path: "/tools/barcode",
    icon: ScanBarcode,
  },
  {
    label: "Scan History",
    description: "Browse stored MongoDB scan records",
    path: "/history",
    icon: History,
  },
];

const MODULE_READINESS = [
  { name: "Scan Persistence & CRUD", phase: "Phase 2", status: "connected", statusLabel: "Active" },
  { name: "Multi-Input Upload & Camera", phase: "Phase 4", status: "planned", statusLabel: "Phase 4" },
  { name: "Bangla & English OCR Engine", phase: "Phase 5", status: "planned", statusLabel: "Phase 5" },
  { name: "PDF & DOCX Forensics", phase: "Phase 6", status: "planned", statusLabel: "Phase 6" },
  { name: "AI Text & Image Forensics", phase: "Phases 7–8", status: "planned", statusLabel: "Phases 7–8" },
  { name: "QR & Barcode Security Engines", phase: "Phases 11–12", status: "planned", statusLabel: "Phases 11–12" },
];

function formatShortDate(isoString) {
  if (!isoString) return "—";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function DashboardPage() {
  const [summary, setSummary] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadDashboard = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await getDashboardSummary();
      setSummary(data);
    } catch (err) {
      setError(err.message || "Failed to load dashboard statistics.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const totalScans = summary?.total_scans ?? 0;
  const lowRisk = summary?.low_risk ?? 0;
  const mediumRisk = summary?.medium_risk ?? 0;
  const highRisk = summary?.high_risk ?? 0;
  const unscoredScans = summary?.unscored_scans ?? 0;
  const recentScans = summary?.recent_scans ?? [];
  const scanActivity = summary?.scan_activity ?? [];
  const inputBreakdown = summary?.input_type_breakdown ?? [];

  const scoredCount = lowRisk + mediumRisk + highRisk;
  const riskChartData = [
    { name: "Low (0–29)", count: lowRisk, color: "#34D399" },
    { name: "Medium (30–59)", count: mediumRisk, color: "#FBBF24" },
    { name: "High (60–100)", count: highRisk, color: "#FB7185" },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Trust Intelligence Dashboard"
        description="Real-time overview of stored scan records and risk classifications from MongoDB."
        actions={
          <>
            <button
              type="button"
              onClick={loadDashboard}
              disabled={isLoading}
              className="inline-flex items-center gap-2 rounded-lg border border-tm-border bg-tm-card px-3.5 py-2 text-xs font-medium text-tm-text transition hover:bg-tm-elevated disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
              />
              <span>Refresh</span>
            </button>
            <Link
              to="/analysis/new"
              className="inline-flex items-center gap-2 rounded-lg bg-tm-purple px-3.5 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light"
            >
              <PlusCircle aria-hidden="true" className="h-3.5 w-3.5" />
              <span>New Analysis</span>
            </Link>
          </>
        }
      />

      {error && (
        <ErrorMessage
          title="Dashboard statistics unavailable"
          message={error}
          onRetry={loadDashboard}
        />
      )}

      {isLoading && !summary ? (
        <LoadingState message="Querying MongoDB dashboard summary..." />
      ) : (
        <>
          <section
            aria-label="Key scan metrics"
            className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
          >
            <StatCard
              label="Total Scans"
              value={totalScans}
              subtitle={
                unscoredScans > 0
                  ? `${unscoredScans} queued or unscored record${unscoredScans === 1 ? "" : "s"}`
                  : "All stored records in trustmatrix.scans"
              }
              icon={Layers}
              accent="purple"
            />
            <StatCard
              label="Low-Risk Scans"
              value={lowRisk}
              subtitle="Scored 0–29 (excludes unscored)"
              icon={ShieldCheck}
              accent="emerald"
            />
            <StatCard
              label="Medium-Risk Scans"
              value={mediumRisk}
              subtitle="Scored 30–59"
              icon={TriangleAlert}
              accent="amber"
            />
            <StatCard
              label="High-Risk Scans"
              value={highRisk}
              subtitle="Scored 60–100"
              icon={ShieldAlert}
              accent="rose"
            />
          </section>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <SectionCard
              title="Risk Distribution"
              subtitle="Breakdown of completed scans with assigned risk scores"
            >
              {scoredCount > 0 ? (
                <div className="h-64 w-full min-w-0">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={riskChartData}
                      margin={{ top: 8, right: 12, left: -16, bottom: 4 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#292D40" />
                      <XAxis
                        dataKey="name"
                        tick={{ fill: "#9CA3AF", fontSize: 12 }}
                        axisLine={{ stroke: "#292D40" }}
                      />
                      <YAxis
                        allowDecimals={false}
                        tick={{ fill: "#9CA3AF", fontSize: 12 }}
                        axisLine={{ stroke: "#292D40" }}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#151827",
                          borderColor: "#292D40",
                          borderRadius: "8px",
                          color: "#F5F5F7",
                          fontSize: "12px",
                        }}
                      />
                      <Bar dataKey="count" radius={[6, 6, 0, 0]}>
                        {riskChartData.map((entry) => (
                          <Cell key={entry.name} fill={entry.color} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState
                  icon={BarChart3}
                  title="No Scored Scans Yet"
                  description="Risk distribution charts appear automatically once scans receive evaluated risk scores in MongoDB."
                />
              )}
            </SectionCard>

            <SectionCard
              title="Scan Activity"
              subtitle="Daily scan volume aggregated from MongoDB timestamps"
            >
              {scanActivity.length > 0 ? (
                <div className="h-64 w-full min-w-0">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={scanActivity}
                      margin={{ top: 8, right: 12, left: -16, bottom: 4 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#292D40" />
                      <XAxis
                        dataKey="date"
                        tick={{ fill: "#9CA3AF", fontSize: 12 }}
                        axisLine={{ stroke: "#292D40" }}
                      />
                      <YAxis
                        allowDecimals={false}
                        tick={{ fill: "#9CA3AF", fontSize: 12 }}
                        axisLine={{ stroke: "#292D40" }}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#151827",
                          borderColor: "#292D40",
                          borderRadius: "8px",
                          color: "#F5F5F7",
                          fontSize: "12px",
                        }}
                      />
                      <Bar dataKey="count" fill="#8B5CF6" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState
                  icon={Activity}
                  title="No Scan Activity Recorded"
                  description="No scans exist in the trustmatrix database yet. Real daily activity counts will render here once records are created."
                />
              )}
            </SectionCard>
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
            <SectionCard
              title="Recent Scans"
              subtitle="Latest records stored in MongoDB"
              className="xl:col-span-2"
              action={
                <Link
                  to="/history"
                  className="inline-flex items-center gap-1 text-xs font-medium text-tm-purple-light hover:text-tm-text transition"
                >
                  <span>View all</span>
                  <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Link>
              }
            >
              {recentScans.length > 0 ? (
                <div
                  tabIndex={0}
                  role="region"
                  aria-label="Recent scans table"
                  className="tm-table-wrapper"
                >
                  <table className="tm-responsive-table text-left text-sm">
                    <thead>
                      <tr className="border-b border-tm-border bg-tm-sidebar text-xs uppercase tracking-wider text-tm-muted">
                        <th className="px-3 py-2.5 font-medium">Filename</th>
                        <th className="px-3 py-2.5 font-medium">Type</th>
                        <th className="px-3 py-2.5 font-medium">Status</th>
                        <th className="px-3 py-2.5 font-medium">Risk</th>
                        <th className="px-3 py-2.5 font-medium">Created</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-tm-border/70">
                      {recentScans.map((scan) => (
                        <tr
                          key={scan.scan_id}
                          className="hover:bg-tm-elevated/60 transition"
                        >
                          <th
                            scope="row"
                            data-label="Filename"
                            className="px-3 py-3 font-medium text-tm-text"
                          >
                            <Link
                              to={`/history/${encodeURIComponent(scan.scan_id)}`}
                              className="hover:text-tm-purple-light underline-offset-2 hover:underline truncate max-w-[200px] inline-block"
                            >
                              {scan.original_filename || "Untitled input"}
                            </Link>
                          </th>
                          <td
                            data-label="Type"
                            className="px-3 py-3 capitalize text-tm-muted"
                          >
                            {scan.input_type}
                          </td>
                          <td data-label="Status" className="px-3 py-3">
                            <StatusBadge status={scan.status} />
                          </td>
                          <td data-label="Risk" className="px-3 py-3">
                            <RiskBadge score={scan.risk_score} />
                          </td>
                          <td
                            data-label="Created"
                            className="px-3 py-3 text-xs text-tm-muted whitespace-nowrap"
                          >
                            {formatShortDate(scan.created_at)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState
                  icon={History}
                  title="No Scan Records Found"
                  description="Your MongoDB scans collection is currently empty. Explore the analysis modules to review upcoming inspection workflows."
                  action={
                    <Link
                      to="/analysis/new"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25"
                    >
                      <span>Explore Analysis Modules</span>
                      <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                    </Link>
                  }
                />
              )}
            </SectionCard>

            <SectionCard
              title="Detection Overview"
              subtitle={
                inputBreakdown.length > 0
                  ? "Stored scans grouped by input category"
                  : "Platform forensic engine schedule"
              }
            >
              {inputBreakdown.length > 0 ? (
                <ul className="space-y-3">
                  {inputBreakdown.map((item) => (
                    <li
                      key={item.input_type}
                      className="flex items-center justify-between rounded-lg border border-tm-border bg-tm-bg/60 px-3.5 py-2.5"
                    >
                      <span className="text-sm font-medium capitalize text-tm-text">
                        {item.input_type}
                      </span>
                      <span className="rounded-md bg-tm-elevated px-2.5 py-0.5 text-xs font-semibold text-tm-purple-light tabular-nums">
                        {item.count}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <ul className="space-y-2.5">
                  {MODULE_READINESS.map((mod) => (
                    <li
                      key={mod.name}
                      className="flex items-center justify-between gap-2 rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2"
                    >
                      <span className="text-xs font-medium text-tm-text truncate">
                        {mod.name}
                      </span>
                      <StatusBadge status={mod.status} label={mod.statusLabel} />
                    </li>
                  ))}
                </ul>
              )}
            </SectionCard>
          </div>

          <SectionCard
            title="Quick Actions"
            subtitle="Jump directly to any TrustMatrix AI workspace module"
          >
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {QUICK_ACTIONS.map((action) => {
                const Icon = action.icon;
                return (
                  <Link
                    key={action.path}
                    to={action.path}
                    className="group flex items-start gap-3.5 rounded-xl border border-tm-border bg-tm-bg/60 p-4 transition hover:border-tm-purple/45 hover:bg-tm-elevated/70 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
                  >
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-tm-border bg-tm-elevated text-tm-purple-light group-hover:border-tm-purple/40">
                      <Icon aria-hidden="true" className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-semibold text-tm-text group-hover:text-tm-purple-light transition">
                        {action.label}
                      </p>
                      <p className="mt-0.5 text-xs text-tm-muted">
                        {action.description}
                      </p>
                    </div>
                    <ArrowRight
                      aria-hidden="true"
                      className="mt-1 h-4 w-4 shrink-0 text-tm-muted group-hover:text-tm-purple-light transition"
                    />
                  </Link>
                );
              })}
            </div>
          </SectionCard>
        </>
      )}
    </div>
  );
}
