"""
LLM Reasoning Agent — the ONLY place in the system that calls the Anthropic API.

Responsibilities:
- Build the prompt (via PromptBuilder)
- Call claude-opus-4-6 with extended thinking + prompt caching
- Parse and validate the structured JSON response
- Convert to internal AgentDecision model
- Write to audit log (before and after)
- Handle Anthropic API errors explicitly — never silently fail

The agent is STATELESS. All context must be passed in ReasoningRequest.
No conversation history is maintained between calls.
"""

import json
import logging
from decimal import Decimal

import anthropic

from ..audit.logger import AuditLogger
from ..config import get_settings
from ..models.reasoning import AgentDecision, ReasoningRequest, ReasoningResponse, SuggestedFix
from .output_schema import AgentDecisionSchema
from .prompt_builder import PromptBuilder

logger = logging.getLogger(__name__)

_settings = get_settings()


class ReasoningAgentError(Exception):
    """Raised when the agent cannot produce a valid structured response."""


def _parse_text_response(raw: str) -> dict[str, object]:
    """
    Strip optional markdown fences and parse JSON from a model response.

    The model is instructed to return bare JSON, but occasionally wraps it in
    ```json ... ``` fences. This function handles both cases and raises
    ReasoningAgentError (not json.JSONDecodeError) so callers have one error type.
    """
    text = raw
    if text.startswith("```"):
        # Split on the opening fence, drop the optional "json" language tag
        inner = text.split("```", maxsplit=2)[1]
        text = inner.removeprefix("json").strip()

    try:
        result = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ReasoningAgentError(
            f"LLM response is not valid JSON: {exc}\nRaw: {raw[:500]}"
        ) from exc

    if not isinstance(result, dict):
        raise ReasoningAgentError(
            f"LLM response parsed to {type(result).__name__}, expected a JSON object"
        )
    return result


class ReasoningAgent:
    def __init__(self, audit_logger: AuditLogger) -> None:
        self._client = anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY from env
        self._prompt_builder = PromptBuilder()
        self._audit = audit_logger

    async def explain_break(self, request: ReasoningRequest) -> ReasoningResponse:
        """
        Produce a structured explanation for a trade break.

        Raises ReasoningAgentError if the API call fails or the response
        cannot be parsed/validated. The caller (workflow engine) is responsible
        for deciding whether to retry or route to HITL.
        """
        await self._audit.log_reasoning_requested(request)

        system_prompt = self._prompt_builder.build_system_prompt()
        user_prompt = self._prompt_builder.build_user_prompt(request)

        try:
            response = await self._client.messages.create(
                model=_settings.llm_model,
                max_tokens=_settings.llm_max_tokens,
                system=[
                    {
                        "type": "text",
                        "text": system_prompt,
                        # Cache the stable system prompt — saves ~90% on input tokens
                        # for repeated calls in the same workflow run.
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user_prompt}],
            )
        except anthropic.APIConnectionError as exc:
            raise ReasoningAgentError(f"Anthropic API connection failed: {exc}") from exc
        except anthropic.RateLimitError as exc:
            raise ReasoningAgentError(f"Anthropic rate limit exceeded: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise ReasoningAgentError(
                f"Anthropic API error status={exc.status_code}: {exc.message}"
            ) from exc

        # Extract text content block
        text_blocks = [b for b in response.content if b.type == "text"]
        if not text_blocks:
            raise ReasoningAgentError(
                f"No text block in Anthropic response (stop_reason={response.stop_reason})"
            )

        raw_text = text_blocks[0].text.strip()

        parsed_dict = _parse_text_response(raw_text)
        try:
            parsed = AgentDecisionSchema.model_validate(parsed_dict)
        except ValueError as exc:
            raise ReasoningAgentError(
                f"LLM response failed schema validation: {exc}\nRaw: {raw_text[:500]}"
            ) from exc

        # Ensure break_id matches what we asked about (guard against hallucination)
        if parsed.break_id != request.break_id:
            logger.warning(
                "LLM returned wrong break_id expected=%s got=%s — correcting",
                request.break_id,
                parsed.break_id,
            )
            parsed_dict["break_id"] = request.break_id
            parsed = AgentDecisionSchema.model_validate(parsed_dict)

        decision = AgentDecision(
            break_id=request.break_id,
            explanation=parsed.explanation,
            root_cause_category=parsed.root_cause_category,
            confidence=Decimal(str(parsed.confidence)),
            suggested_fixes=[
                SuggestedFix(
                    action=fix.action,
                    target_field=fix.target_field,
                    corrected_value=fix.corrected_value,
                    rationale=fix.rationale,
                )
                for fix in parsed.suggested_fixes
            ],
            # Override requires_human_review if confidence is below threshold,
            # regardless of what the model says.
            requires_human_review=(
                parsed.requires_human_review
                or parsed.confidence < _settings.confidence_human_required
            ),
            auto_resolvable=(
                parsed.auto_resolvable
                and parsed.confidence >= _settings.confidence_human_required
            ),
            model_version=_settings.llm_model,
        )

        result = ReasoningResponse(
            request=request,
            decision=decision,
            raw_anthropic_response_id=response.id,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

        await self._audit.log_reasoning_completed(result)
        return result
