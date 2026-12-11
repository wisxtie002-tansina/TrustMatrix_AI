import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlignLeft,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Cpu,
  FileText,
  History,
  Hourglass,
  Layers,
  PlusCircle,
  QrCode,
  RefreshCw,
  ScanBarcode,
  ScanEye,
  ShieldAlert,
  XCircle,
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
import { RiskLevelBadge } from "../components/ModuleStatusBadge.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatCard from "../components/StatCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { getDashboardOverview } from "../services/api.js";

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

const RISK_COLORS = {
  Low: "#34D399",
  Moderate: "#FBBF24",
  High: "#FB7185",
  Critical: "#E11D48",
  "Insufficient Evidence": "#94A3B8",
};

const ENGINE_BADGE = {
  available: { status: "connected", label: "Available" },
  degraded: { status: "queued", label: "Limited" },
  unavailable: { status: "failed", label: "Unavailable" },
};

const TALLY_COLUMNS = [
  { key: "completed", label: "Completed", cls: "text-emerald-300" },
  { key: "insufficient_evidence", label: "Insufficient", cls: "text-amber-300" },
  { key: "processing", label: "Processing", cls: "text-tm-purple-light" },
  { key: "pending", label: "Pending", cls: "text-tm-muted" },
  { key: "failed", label: "Failed", cls: "text-rose-300" },
];

const TOOLTIP_STYLE = {
  backgroundColor: "#151827",
  borderColor: "#292D40",
  borderRadius: "8px",
  color: "#F5F5F7",
  fontSize: "12px",
};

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

function SimpleBarChart({ data, dataKey = "count", xKey, colors, fill = "#8B5CF6", label }) {
  return (
    <div className="h-64 w-full min-w-0" role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 12, left: -16, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#292D40" />
          <XAxis dataKey={xKey} tick={{ fill: "#9CA3AF", fontSize: 11 }} axisLine={{ stroke: "#292D40" }} interval={0} />
          <YAxis allowDecimals={false} tick={{ fill: "#9CA3AF", fontSize: 12 }} axisLine={{ stroke: "#292D40" }} />
          <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "rgba(139,92,246,0.08)" }} />
          <Bar dataKey={dataKey} radius={[6, 6, 0, 0]} fill={fill}>
            {colors && data.map((entry) => <Cell key={entry[xKey]} fill={colors[entry[xKey]] || fill} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function DashboardPage() {
  const [overview, setOverview] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadDashboard = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await getDashboardOverview(8);
      if (!data || typeof data !== "object") throw new Error("Received an empty dashboard response.");
      setOverview(data);
    } catch (err) {
      setError(err.message || "Failed to load dashboard statistics.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const totalScans = overview?.total_scans ?? 0;
  const analyses = overview?.analyses ?? { with_results: 0, processing: 0, pending: 0, failed: 0 };
  const riskData = overview?.risk_distribution ?? [];
  const assessed = overview?.risk_assessed_scans ?? 0;
  const notAssessed = overview?.risk_not_assessed_scans ?? 0;
  const recentScans = overview?.recent_scans ?? [];
  const activity = overview?.activity ?? [];
  const byType = overview?.scans_by_type ?? [];
  const tallies = overview?.module_tallies ?? [];
  const engines = overview?.engines ?? [];
  const qrBands = overview?.qr_band_distribution ?? [];
  const qrAnalyzed = qrBands.reduce((sum, item) => sum + item.count, 0);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Trust Intelligence Dashboard"
        description="Unified overview of stored scans, analysis progress, Phase 11 risk assessments and engine availability."
        actions={
          <>
            <button
              type="button"
              onClick={loadDashboard}
              disabled={isLoading}
              className="inline-flex items-center gap-2 rounded-lg border border-tm-border bg-tm-card px-3.5 py-2 text-xs font-medium text-tm-text transition hover:bg-tm-elevated disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
            >
              <RefreshCw aria-hidden="true" className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} />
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

      {error && <ErrorMessage title="Dashboard statistics unavailable" message={error} onRetry={loadDashboard} />}

      {isLoading && !overview ? (
        <LoadingState message="Loading the unified dashboard..." />
      ) : !overview ? null : (
        <>
          <section aria-label="Key metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              label="Total Scans"
              value={totalScans}
              subtitle="All stored scan records"
              icon={Layers}
              accent="purple"
            />
            <StatCard
              label="Analyses With Results"
              value={analyses.with_results}
              subtitle="Module results stored across all scans"
              icon={CheckCircle2}
              accent="emerald"
            />
            <StatCard
              label="Pending or Processing"
              value={analyses.pending + analyses.processing}
              subtitle={`${analyses.processing} processing · ${analyses.pending} not yet run`}
              icon={Hourglass}
              accent="amber"
            />
            <StatCard
              label="Failed Analyses"
              value={analyses.failed}
              subtitle="Latest attempt failed"
              icon={XCircle}
              accent="rose"
            />
          </section>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <SectionCard
              title="Risk Distribution"
              subtitle={`Latest Phase 11 assessment per scan · ${assessed} assessed, ${notAssessed} not assessed`}
            >
              {assessed > 0 ? (
                <>
                  <SimpleBarChart
                    data={riskData.map((d) => ({ level: d.key, count: d.count }))}
                    xKey="level"
                    colors={RISK_COLORS}
                    label={`Risk levels of ${assessed} assessed scans`}
                  />
                  <p className="mt-2 text-[11px] text-tm-muted">
                    Risk levels are indicators of how strongly the evidence warrants review, not probabilities of fraud.
                  </p>
                </>
              ) : (
                <EmptyState
                  icon={BarChart3}
                  title="No Risk Assessments Yet"
                  description="Generate a Phase 11 risk assessment from a scan's detail page. Scans without one are counted as not assessed, never as low risk."
                />
              )}
            </SectionCard>

            <SectionCard title="Scan Activity" subtitle="Daily scan volume over the most recent 14 active days">
              {activity.length > 0 ? (
                <SimpleBarChart data={activity} xKey="date" label="Daily scan counts" />
              ) : (
                <EmptyState icon={Activity} title="No Scan Activity Recorded" description="Daily activity appears once scans are created." />
              )}
            </SectionCard>
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
            <SectionCard
              title="Recent Scans"
              subtitle="Latest records with analysis progress and stored risk level"
              className="xl:col-span-2"
              action={
                <Link to="/history" className="inline-flex items-center gap-1 text-xs font-medium text-tm-purple-light hover:text-tm-text transition">
                  <span>View all</span>
                  <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Link>
              }
            >
              {recentScans.length > 0 ? (
                <div tabIndex={0} role="region" aria-label="Recent scans table" className="tm-table-wrapper">
                  <table className="tm-responsive-table text-left text-sm">
                    <thead>
                      <tr className="border-b border-tm-border bg-tm-sidebar text-xs uppercase tracking-wider text-tm-muted">
                        <th className="px-3 py-2.5 font-medium">Filename</th>
                        <th className="px-3 py-2.5 font-medium">Type</th>
                        <th className="px-3 py-2.5 font-medium">Analyses</th>
                        <th className="px-3 py-2.5 font-medium">Risk</th>
                        <th className="px-3 py-2.5 font-medium">Created</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-tm-border/70">
                      {recentScans.map((scan) => (
                        <tr key={scan.scan_id} className="hover:bg-tm-elevated/60 transition">
                          <th scope="row" data-label="Filename" className="px-3 py-3 font-medium text-tm-text">
                            <Link
                              to={`/history/${encodeURIComponent(scan.scan_id)}`}
                              className="hover:text-tm-purple-light underline-offset-2 hover:underline truncate max-w-[200px] inline-block"
                            >
                              {scan.original_filename || "Untitled input"}
                            </Link>
                          </th>
                          <td data-label="Type" className="px-3 py-3 capitalize text-tm-muted">
                            {scan.input_type}
                          </td>
                          <td data-label="Analyses" className="px-3 py-3 text-xs text-tm-muted tabular-nums">
                            {scan.modules_applicable > 0
                              ? `${scan.modules_with_results} of ${scan.modules_applicable} with results`
                              : "None applicable"}
                          </td>
                          <td data-label="Risk" className="px-3 py-3">
                            <RiskLevelBadge level={scan.risk_level} score={scan.risk_score} />
                          </td>
                          <td data-label="Created" className="px-3 py-3 text-xs text-tm-muted whitespace-nowrap">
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
                  description="No scans have been stored yet. Start a new analysis to create the first one."
                  action={
                    <Link
                      to="/analysis/new"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25"
                    >
                      <span>Start an Analysis</span>
                      <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                    </Link>
                  }
                />
              )}
            </SectionCard>

            <SectionCard title="Scan Types" subtitle="Stored scans grouped by input category">
              {byType.length > 0 ? (
                <ul className="space-y-3">
                  {byType.map((item) => (
                    <li
                      key={item.key}
                      className="flex items-center justify-between rounded-lg border border-tm-border bg-tm-bg/60 px-3.5 py-2.5"
                    >
                      <span className="text-sm font-medium capitalize text-tm-text">{item.key}</span>
                      <span className="rounded-md bg-tm-elevated px-2.5 py-0.5 text-xs font-semibold text-tm-purple-light tabular-nums">
                        {item.count}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState icon={Layers} title="No Scans Yet" description="Scan types appear once records exist." />
              )}
              {qrAnalyzed > 0 && (
                <div className="mt-4 rounded-lg border border-tm-border bg-tm-bg/60 p-3 text-xs">
                  <p className="flex items-center gap-1.5 font-medium text-tm-text">
                    <QrCode aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
                    QR security indicator (latest per scan)
                  </p>
                  <p className="mt-1 text-tm-muted">
                    {qrBands
                      .filter((b) => b.count > 0)
                      .map((b) => `${b.key}: ${b.count}`)
                      .join(" · ")}
                  </p>
                </div>
              )}
            </SectionCard>
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
            <SectionCard
              title="Analysis Status by Module"
              subtitle="Scans to which each module applies, by the status of their latest result"
              className="xl:col-span-2"
            >
              {totalScans > 0 ? (
                <div tabIndex={0} role="region" aria-label="Module status table" className="tm-table-wrapper">
                  <table className="tm-responsive-table text-left text-sm">
                    <thead>
                      <tr className="border-b border-tm-border bg-tm-sidebar text-xs uppercase tracking-wider text-tm-muted">
                        <th className="px-3 py-2.5 font-medium">Module</th>
                        <th className="px-3 py-2.5 font-medium">Applies to</th>
                        {TALLY_COLUMNS.map((c) => (
                          <th key={c.key} className="px-3 py-2.5 font-medium">
                            {c.label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-tm-border/70">
                      {tallies.map((t) => (
                        <tr key={t.module}>
                          <th scope="row" data-label="Module" className="px-3 py-2.5 text-xs font-medium text-tm-text">
                            {t.label} <span className="font-normal text-tm-muted">· {t.phase}</span>
                          </th>
                          <td data-label="Applies to" className="px-3 py-2.5 text-xs tabular-nums text-tm-muted">
                            {t.applicable}
                          </td>
                          {TALLY_COLUMNS.map((c) => (
                            <td
                              key={c.key}
                              data-label={c.label}
                              className={`px-3 py-2.5 text-xs tabular-nums ${t[c.key] ? c.cls : "text-tm-muted/50"}`}
                            >
                              {t[c.key]}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState icon={ShieldAlert} title="No Analyses Yet" description="Module progress appears once scans exist." />
              )}
            </SectionCard>

            <SectionCard title="Engine Availability" subtitle="Local readiness reported by each engine">
              {engines.length > 0 ? (
                <ul className="space-y-2">
                  {engines.map((e) => {
                    const badge = ENGINE_BADGE[e.status] || ENGINE_BADGE.unavailable;
                    return (
                      <li key={e.engine} className="rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="flex min-w-0 items-center gap-1.5 truncate text-xs font-medium text-tm-text">
                            <Cpu aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-tm-muted" />
                            {e.label}
                            {e.version && <span className="font-normal text-tm-muted">· {e.version}</span>}
                          </span>
                          <StatusBadge status={badge.status} label={badge.label} />
                        </div>
                        {e.note && <p className="mt-1 text-[11px] text-tm-muted">{e.note}</p>}
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <EmptyState icon={Cpu} title="Engine status unavailable" description="Engine readiness could not be loaded." />
              )}
            </SectionCard>
          </div>

          <SectionCard title="Quick Actions" subtitle="Jump directly to any TrustMatrix AI workspace module">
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
                      <p className="mt-0.5 text-xs text-tm-muted">{action.description}</p>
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
