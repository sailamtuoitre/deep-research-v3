import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, errorMessage } from "../../api/client";
import { createRun, runIdPattern } from "./api";

export function RunHome() {
  const navigate = useNavigate();
  const [question, setQuestion] = useState("");
  const [runId, setRunId] = useState("");
  const [questionError, setQuestionError] = useState("");
  const [requestError, setRequestError] = useState("");
  const [runIdError, setRunIdError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setRequestError("");
    const value = question.trim();
    if (!value) {
      setQuestionError("Nhập câu hỏi nghiên cứu.");
      return;
    }
    setQuestionError("");
    setSubmitting(true);
    try {
      const run = await createRun(value);
      navigate(`/runs/${run.id}`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) {
        setQuestionError(error.message);
      } else {
        setRequestError(errorMessage(error));
      }
    } finally {
      setSubmitting(false);
    }
  }

  function openRun(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = runId.trim();
    if (!runIdPattern.test(value)) {
      setRunIdError("Nhập UUID đầy đủ của lượt nghiên cứu.");
      return;
    }
    navigate(`/runs/${value}`);
  }

  return (
    <>
      <h1>Lượt nghiên cứu</h1>
      <div className="columns">
        <form className="card" onSubmit={submitQuestion}>
          <h2>Tạo lượt nghiên cứu</h2>
          <label htmlFor="question">Câu hỏi nghiên cứu</label>
          <textarea id="question" rows={4} value={question}
            onChange={(event) => { setQuestion(event.target.value); setQuestionError(""); }}
            aria-invalid={Boolean(questionError)}
            aria-describedby={questionError ? "question-error" : undefined}
            placeholder="Ví dụ: Hai phương pháp này cho kết quả khác nhau như thế nào?" />
          {questionError && <p id="question-error" role="alert" className="error">{questionError}</p>}
          {requestError && <p role="alert" className="error">{requestError}</p>}
          <button className="primary" disabled={submitting}>
            {submitting ? "Đang tạo…" : "Tạo lượt nghiên cứu"}
          </button>
        </form>
        <form className="card" onSubmit={openRun}>
          <h2>Mở lượt đã có</h2>
          <label htmlFor="run-id">Run ID</label>
          <input id="run-id" value={runId} spellCheck={false}
            onChange={(event) => { setRunId(event.target.value); setRunIdError(""); }}
            aria-invalid={Boolean(runIdError)}
            aria-describedby={runIdError ? "run-id-error" : undefined}
            placeholder="UUID của lượt nghiên cứu" />
          {runIdError && <p id="run-id-error" role="alert" className="error">{runIdError}</p>}
          <button>Mở lượt nghiên cứu</button>
        </form>
      </div>
    </>
  );
}
