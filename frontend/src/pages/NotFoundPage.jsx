import { Link } from "react-router-dom";
import { ArrowLeft, Compass } from "lucide-react";
import EmptyState from "../components/EmptyState.jsx";
import SectionCard from "../components/SectionCard.jsx";

export default function NotFoundPage() {
  return (
    <SectionCard>
      <EmptyState
        icon={Compass}
        title="Page Not Found (404)"
        description="The requested route does not exist in TrustMatrix AI."
        action={
          <Link
            to="/dashboard"
            className="inline-flex items-center gap-1.5 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90"
          >
            <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Back to Dashboard</span>
          </Link>
        }
      />
    </SectionCard>
  );
}
