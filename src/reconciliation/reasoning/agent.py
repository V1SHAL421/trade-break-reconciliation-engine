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
import os
from decimal import Decimal

import anthropic
import asyncio

from ..audit.logger import AuditLogger
from ..models.audit import AuditEventType
from ..models.reasoning import AgentDecision, ReasoningRequest, ReasoningResponse, SuggestedFix
from .output_schema import AgentDecisionSchema
from .prompt_builder import PromptBuilder

logger = logging.getLogger(__name__)

MODEL = os.getenv("LLM_MODEL", "claude-opus-4-6")
MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "4096"))
CONFIDENCE_HUMAN_THRESHOLD = float(os.getenv("CONFIDENCE_HUMAN_REQUIRED", "0.75"))


class ReasoningAgentError(Exception):
    """Raised when the agent cannot produce a valid structured response."""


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
                model=MODEL,
                max_tokens=MAX_TOKENS,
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

        # Strip markdown fences if the model disobeys instructions
        if raw_text.startswith("```"):
            raw_text = raw_text.split("```")[1]
            if raw_text.startswith("json"):
                raw_text = raw_text[4:]
            raw_text = raw_text.strip()

        # Parse + validate against our schema
        try:
            parsed_dict = json.loads(raw_text)
            parsed = AgentDecisionSchema.model_validate(parsed_dict)
        except (json.JSONDecodeError, ValueError) as exc:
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
                or parsed.confidence < CONFIDENCE_HUMAN_THRESHOLD
            ),
            auto_resolvable=(
                parsed.auto_resolvable
                and parsed.confidence >= CONFIDENCE_HUMAN_THRESHOLD
            ),
            model_version=MODEL,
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
