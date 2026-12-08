import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  FilterX,
  History,
  RefreshCw,
} from "lucide-react";
import EmptyState from "../components/EmptyState.jsx";
import ErrorMessage from "../components/ErrorMessage.jsx";
import LoadingState from "../components/LoadingState.jsx";
import PageHeader from "../components/PageHeader.jsx";
import RiskBadge from "../components/RiskBadge.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { formatFileSize, getScans } from "../services/api.js";

const PAGE_SIZE = 10;

const STATUS_OPTIONS = [
  { value: "", label: "All Statuses" },
  { value: "queued", label: "Queued" },
  { value: "processing", label: "Processing" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
];

const INPUT_TYPE_OPTIONS = [
  { value: "", label: "All Input Types" },
  { value: "document", label: "Document" },
  { value: "image", label: "Image" },
  { value: "text", label: "Text" },
  { value: "qr", label: "QR" },
  { value: "barcode", label: "Barcode" },
];

function formatDateTime(isoString) {
  if (!isoString) return "—";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function ScanHistoryPage() {
  const navigate = useNavigate();
  const [scans, setScans] = useState([]);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");
  const [inputTypeFilter, setInputTypeFilter] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadScans = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await getScans({
        skip: pageIndex * PAGE_SIZE,
        limit: PAGE_SIZE,
        status: statusFilter || undefined,
        inputType: inputTypeFilter || undefined,
      });
      setScans(response.scans);
      setTotal(response.total ?? 0);
    } catch (err) {
      setError(err.message || "Failed to retrieve scan history from backend.");
    } finally {
      setIsLoading(false);
    }
  }, [pageIndex, statusFilter, inputTypeFilter]);

  useEffect(() => {
    loadScans();
  }, [loadScans]);

  const hasFilters = Boolean(statusFilter || inputTypeFilter);
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const startRecord = total === 0 ? 0 : pageIndex * PAGE_SIZE + 1;
  const endRecord = Math.min(total, (pageIndex + 1) * PAGE_SIZE);

  const handleResetFilters = () => {
    setStatusFilter("");
    setInputTypeFilter("");
    setPageIndex(0);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Scan History"
        description="Browse and filter scan records persisted in the MongoDB trustmatrix.scans collection."
        actions={
          <button
            type="button"
            onClick={loadScans}
            disabled={isLoading}
            className="inline-flex items-center gap-2 rounded-lg border border-tm-border bg-tm-card px-3.5 py-2 text-xs font-medium text-tm-text transition hover:bg-tm-elevated disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
          >
            <RefreshCw
              aria-hidden="true"
              className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
            />
            <span>Refresh</span>
          </button>
        }
      />

      <SectionCard
        title="Filters"
        subtitle="Filter stored records by scan status or input category"
      >
        <div className="flex flex-col sm:flex-row sm:items-end gap-3">
          <div className="flex-1 min-w-[160px]">
            <label
              htmlFor="history-status-filter"
              className="block text-xs font-medium text-tm-muted mb-1.5"
            >
              Status
            </label>
            <select
              id="history-status-filter"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value);
                setPageIndex(0);
              }}
              className="w-full rounded-lg border border-tm-border bg-tm-bg px-3 py-2 text-xs text-tm-text focus:border-tm-purple focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple/40"
            >
              {STATUS_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="flex-1 min-w-[160px]">
            <label
              htmlFor="history-type-filter"
              className="block text-xs font-medium text-tm-muted mb-1.5"
            >
              Input Type
            </label>
            <select
              id="history-type-filter"
              value={inputTypeFilter}
              onChange={(event) => {
                setInputTypeFilter(event.target.value);
                setPageIndex(0);
              }}
              className="w-full rounded-lg border border-tm-border bg-tm-bg px-3 py-2 text-xs text-tm-text focus:border-tm-purple focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple/40"
            >
              {INPUT_TYPE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          {hasFilters && (
            <button
              type="button"
              onClick={handleResetFilters}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-3.5 py-2 text-xs font-medium text-tm-muted transition hover:text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
            >
              <FilterX aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Clear Filters</span>
            </button>
          )}
        </div>
      </SectionCard>

      {error && (
        <ErrorMessage
          title="Could not load scan history"
          message={error}
          onRetry={loadScans}
        />
      )}

      {isLoading ? (
        <LoadingState message="Fetching scan records from MongoDB..." />
      ) : scans.length === 0 ? (
        <SectionCard>
          <EmptyState
            icon={History}
            title={
              hasFilters
                ? "No Matching Scan Records"
                : "No Scans Recorded Yet"
            }
            description={
              hasFilters
                ? "No stored scan records match the active status and input type filters."
                : "The MongoDB trustmatrix.scans collection currently contains zero records."
            }
            action={
              hasFilters ? (
                <button
                  type="button"
                  onClick={handleResetFilters}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25"
                >
                  <FilterX aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Reset Filters</span>
                </button>
              ) : (
                <Link
                  to="/analysis/new"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25"
                >
                  <span>Go to New Analysis</span>
                  <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Link>
              )
            }
          />
        </SectionCard>
      ) : (
        <SectionCard
          title="Stored Scan Records"
          subtitle={`Showing ${startRecord}–${endRecord} of ${total} record${total === 1 ? "" : "s"}`}
        >
          <div
            tabIndex={0}
            role="region"
            aria-label="Scan history table"
            className="tm-table-wrapper"
          >
            <table className="tm-responsive-table text-left text-sm">
              <thead>
                <tr className="border-b border-tm-border bg-tm-sidebar text-xs uppercase tracking-wider text-tm-muted">
                  <th className="px-3 py-2.5 font-medium">Scan ID</th>
                  <th className="px-3 py-2.5 font-medium">Filename</th>
                  <th className="px-3 py-2.5 font-medium">Input Type</th>
                  <th className="px-3 py-2.5 font-medium">File Size</th>
                  <th className="px-3 py-2.5 font-medium">Status</th>
                  <th className="px-3 py-2.5 font-medium">Risk Score</th>
                  <th className="px-3 py-2.5 font-medium">Created Date</th>
                  <th className="px-3 py-2.5 font-medium text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-tm-border/70">
                {scans.map((scan) => {
                  const detailPath = `/history/${encodeURIComponent(scan.scan_id)}`;
                  return (
                    <tr
                      key={scan.scan_id}
                      onClick={() => navigate(detailPath)}
                      className="cursor-pointer transition hover:bg-tm-elevated/70"
                    >
                      <th
                        scope="row"
                        data-label="Scan ID"
                        className="px-3 py-3 font-mono text-xs text-tm-purple-light"
                      >
                        <span title={scan.scan_id}>
                          {scan.scan_id.slice(0, 8)}…
                        </span>
                      </th>
                      <td
                        data-label="Filename"
                        className="px-3 py-3 font-medium text-tm-text max-w-[220px] truncate"
                      >
                        {scan.original_filename || "Untitled input"}
                      </td>
                      <td
                        data-label="Input Type"
                        className="px-3 py-3 capitalize text-tm-muted"
                      >
                        {scan.input_type}
                      </td>
                      <td
                        data-label="File Size"
                        className="px-3 py-3 text-xs text-tm-muted whitespace-nowrap"
                      >
                        {formatFileSize(scan.size_bytes)}
                      </td>
                      <td data-label="Status" className="px-3 py-3">
                        <StatusBadge status={scan.status} />
                      </td>
                      <td data-label="Risk Score" className="px-3 py-3">
                        <RiskBadge score={scan.risk_score} />
                      </td>
                      <td
                        data-label="Created Date"
                        className="px-3 py-3 text-xs text-tm-muted whitespace-nowrap"
                      >
                        {formatDateTime(scan.created_at)}
                      </td>
                      <td
                        data-label="Action"
                        className="px-3 py-3 text-right"
                        onClick={(event) => event.stopPropagation()}
                      >
                        <Link
                          to={detailPath}
                          className="inline-flex items-center gap-1 rounded-md border border-tm-border bg-tm-elevated px-2.5 py-1 text-xs font-medium text-tm-text transition hover:border-tm-purple/45 hover:text-tm-purple-light"
                        >
                          <span>Details</span>
                          <ArrowRight aria-hidden="true" className="h-3 w-3" />
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="mt-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-t border-tm-border pt-4 text-xs text-tm-muted">
            <span>
              Page <strong className="text-tm-text">{pageIndex + 1}</strong> of{" "}
              <strong className="text-tm-text">{totalPages}</strong>
            </span>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={pageIndex === 0}
                onClick={() => setPageIndex((prev) => Math.max(0, prev - 1))}
                className="inline-flex items-center gap-1 rounded-lg border border-tm-border bg-tm-elevated px-3 py-1.5 font-medium text-tm-text transition hover:border-tm-purple/40 disabled:cursor-not-allowed disabled:opacity-45"
              >
                <ChevronLeft aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Previous</span>
              </button>
              <button
                type="button"
                disabled={pageIndex + 1 >= totalPages}
                onClick={() => setPageIndex((prev) => prev + 1)}
                className="inline-flex items-center gap-1 rounded-lg border border-tm-border bg-tm-elevated px-3 py-1.5 font-medium text-tm-text transition hover:border-tm-purple/40 disabled:cursor-not-allowed disabled:opacity-45"
              >
                <span>Next</span>
                <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </SectionCard>
      )}
    </div>
  );
}
