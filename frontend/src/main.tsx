import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes, useParams } from "react-router-dom";
import { RunDetailPage } from "./features/runs/RunDetailPage";
import { RunHome } from "./features/runs/RunHome";
import "./styles/tokens.css";
import "./styles/app.css";

function RunRoute() {
  const { runId } = useParams();
  return <RunDetailPage key={runId} />;
}

createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <header className="header">
      <Link className="brand" to="/">Deep Research</Link>
      <nav aria-label="Điều hướng chính"><Link to="/">Lượt nghiên cứu</Link></nav>
    </header>
    <main>
      <Routes>
        <Route path="/" element={<RunHome />} />
        <Route path="/runs/:runId" element={<RunRoute />} />
        <Route path="*" element={<><h1>Không tìm thấy trang</h1><Link to="/">Về trang chủ</Link></>} />
      </Routes>
    </main>
  </BrowserRouter>,
);
