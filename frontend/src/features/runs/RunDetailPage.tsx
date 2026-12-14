import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { errorMessage } from "../../api/client";
import { stages, statusLabel } from "../../labels";
import { getRun, runIdPattern, type Run } from "./api";

function formatDate(value: string) {
  return new Intl.DateTimeFormat("vi-VN", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(value));
}

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const [run, setRun] = useState<Run>();
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!runIdPattern.test(runId)) return;
    const controller = new AbortController();
    getRun(runId, controller.signal)
      .then(setRun)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(errorMessage(reason));
      });
    return () => controller.abort();
  }, [runId, refresh]);

  if (!runIdPattern.test(runId)) {
    return <><h1>Run ID không hợp lệ</h1><Link to="/">Quay lại lượt nghiên cứu</Link></>;
  }
  if (error) {
    return (
      <div className="card">
        <h1>Không thể mở lượt nghiên cứu</h1>
        <p role="alert" className="error">{error}</p>
        <button onClick={() => { setError(""); setRefresh((value) => value + 1); }}>Thử lại</button>
      </div>
    );
  }
  if (!run || run.id.toLowerCase() !== runId.toLowerCase()) {
    return <p role="status">Đang tải lượt nghiên cứu…</p>;
  }

  const stage = run.stage?.toLowerCase().replaceAll("_", " ") ?? "planning";
  const currentStage = stages.findIndex((name) => name.toLowerCase() === stage);
  const waiting = run.status === "pending_a1" || run.status === "plan_revision_requested";
  return (
    <>
      <span className={waiting ? "chip waiting" : "chip"}>{statusLabel(run.status)}</span>
      <h1>{run.question}</h1>
      <nav className="card progress" aria-label="Các bước nghiên cứu">
        <ol>
          {stages.map((name, index) => (
            <li key={name} aria-current={index === currentStage ? "step" : undefined}>
              <span className="step-number" aria-hidden="true">{index + 1}</span>
              <span>{name}</span>
            </li>
          ))}
        </ol>
      </nav>
      <div className="columns detail-columns">
        <section className="card">
          <h2>Chi tiết lượt nghiên cứu</h2>
          <dl>
            <dt>Run ID</dt><dd><code>{run.id}</code></dd>
            <dt>Phiên bản trạng thái</dt><dd>{run.state_version}</dd>
          </dl>
        </section>
        <section className="card">
          <h2>Thời gian</h2>
          <dl>
            <dt>Đã tạo</dt><dd><time dateTime={run.created_at}>{formatDate(run.created_at)}</time></dd>
            <dt>Cập nhật lần cuối</dt><dd><time dateTime={run.updated_at}>{formatDate(run.updated_at)}</time></dd>
          </dl>
        </section>
      </div>
    </>
  );
}
