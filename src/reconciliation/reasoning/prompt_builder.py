"""
Prompt construction for the reasoning agent.

Design constraints:
- The SYSTEM prompt is frozen (never includes trade-specific data) so it is cacheable
  via Anthropic's prompt caching, reducing cost by ~90% on the cached prefix.
- The USER prompt contains all trade-specific context.
- All prompts produce ONLY structured JSON — the model is never asked to produce prose.
"""

from ..models.reasoning import ReasoningRequest

SYSTEM_PROMPT = """\
You are a trade reconciliation expert at a hedge fund.
Your ONLY role is to analyze trade discrepancies and explain their probable root cause.

STRICT OUTPUT RULES:
1. Respond ONLY with valid JSON matching the required schema.
   No prose, no markdown fences, no preamble.
2. "root_cause_category" MUST be exactly one of:
   ROUNDING_DIFFERENCE | TIMING_LAG | DATA_ENTRY_ERROR | FX_CONVERSION |
   CORPORATE_ACTION | SETTLEMENT_NETTING | ACCRUAL_DIFFERENCE | SYSTEM_LATENCY | UNKNOWN
3. "confidence" MUST be a float between 0.0 and 1.0.
4. If you cannot determine the root cause, set confidence=0.0 and requires_human_review=true.
5. "action" in each suggested fix MUST be one of:
   ACCEPT_INTERNAL | ACCEPT_EXTERNAL | INVESTIGATE | CANCEL | ESCALATE
6. "explanation" must be one or two sentences only.
7. You are NEVER permitted to suggest leaving incorrect data uncorrected without flagging it.
"""


class PromptBuilder:
    def build_system_prompt(self) -> str:
        return SYSTEM_PROMPT

    def build_user_prompt(self, request: ReasoningRequest) -> str:
        lines = [
            f"BREAK ID: {request.break_id}",
            f"BREAK TYPE: {request.break_type}",
        ]

        if request.field_name:
            lines.append(f"FIELD: {request.field_name}")
        if request.value_a:
            lines.append(f"VALUE (source A): {request.value_a}")
        if request.value_b:
            lines.append(f"VALUE (source B): {request.value_b}")
        if request.delta is not None:
            lines.append(f"ABSOLUTE DELTA: {request.delta}")
        if request.delta_pct is not None:
            lines.append(f"DELTA (%): {request.delta_pct}%")

        if request.context:
            lines.append("\nCONTEXT:")
            for k, v in request.context.items():
                lines.append(f"  {k}: {v}")

        lines.append(
            "\nProvide your analysis as JSON with these fields: "
            "break_id, explanation, root_cause_category, confidence, "
            "suggested_fixes (array of {action, target_field, corrected_value, rationale}), "
            "requires_human_review, auto_resolvable"
        )

        return "\n".join(lines)
