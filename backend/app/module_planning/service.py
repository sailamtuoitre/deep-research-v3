from pydantic import BaseModel


class ResearchPlan(BaseModel):
    research_question: str
    objective: str
    scope: str
    inclusion_criteria: list[str]
    search_queries: list[str]


def generate_plan(research_question: str) -> ResearchPlan:
    """Tạo bản nháp kế hoạch từ câu hỏi nghiên cứu."""
    return ResearchPlan(
        research_question=research_question,
        objective=f"Tổng hợp bằng chứng để trả lời câu hỏi: {research_question}",
        scope="Các nghiên cứu trực tiếp liên quan đến câu hỏi nghiên cứu.",
        inclusion_criteria=[
            "Nghiên cứu trực tiếp đề cập đến chủ đề của câu hỏi.",
            "Tài liệu mô tả phương pháp và báo cáo kết quả có thể trích xuất.",
        ],
        search_queries=[research_question],
    )
