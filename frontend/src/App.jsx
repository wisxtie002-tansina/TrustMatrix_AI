import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import AppLayout from "./components/AppLayout.jsx";
import BarcodeScannerPage from "./pages/BarcodeScannerPage.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import DocumentAnalysisPage from "./pages/DocumentAnalysisPage.jsx";
import ImageForensicsPage from "./pages/ImageForensicsPage.jsx";
import KnowledgeSearchPage from "./pages/KnowledgeSearchPage.jsx";
import NewAnalysisPage from "./pages/NewAnalysisPage.jsx";
import NotFoundPage from "./pages/NotFoundPage.jsx";
import QrScannerPage from "./pages/QrScannerPage.jsx";
import ScanDetailPage from "./pages/ScanDetailPage.jsx";
import ScanHistoryPage from "./pages/ScanHistoryPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";
import TextAnalysisPage from "./pages/TextAnalysisPage.jsx";

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppLayout />}>
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/analysis/new" element={<NewAnalysisPage />} />
          <Route path="/analysis/document" element={<DocumentAnalysisPage />} />
          <Route path="/analysis/text" element={<TextAnalysisPage />} />
          <Route path="/analysis/image" element={<ImageForensicsPage />} />
          <Route path="/tools/qr" element={<QrScannerPage />} />
          <Route path="/tools/barcode" element={<BarcodeScannerPage />} />
          <Route path="/knowledge" element={<KnowledgeSearchPage />} />
          <Route path="/history" element={<ScanHistoryPage />} />
          <Route path="/history/:scanId" element={<ScanDetailPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
