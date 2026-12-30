import asyncio
import base64
import json
import logging
import re
from typing import Any, AsyncIterator, Callable, Dict, List, Optional

import httpx
from openai import AsyncOpenAI, APIConnectionError, APIStatusError

from app.llm.llm_client import LLMClient, ToolCallInfo, ToolCallResult
from app.llm.neon_pile import get_pile_system_prompt
from app.core.context_manager import get_context_manager

logger = logging.getLogger(__name__)

# Busy-gateway statuses. 401/403/404 are a bad key or a wrong model id.
_GATEWAY_RETRY_STATUSES = {408, 409, 425, 429, 500, 502, 503, 504}
_GATEWAY_RETRY_ATTEMPTS = 4
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)
_THINK_OPEN = "<think>"
_THINK_CLOSE = "</think>"


def strip_think_blocks(text: str) -> str:
    """Drop a Qwen reasoning trace if thinking was not fully disabled."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK.sub("", text)
    lower = cleaned.lower()
    open_at = lower.find(_THINK_OPEN)
    if open_at >= 0 and _THINK_CLOSE not in lower[open_at:]:
        cleaned = cleaned[:open_at]
    return cleaned.strip()


def _retry_after_seconds(exc: APIStatusError) -> Optional[float]:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        raw = headers.get("retry-after")
    except Exception:
        return None
    if raw is None or raw == "":
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return None


class _ThinkStreamFilter:
    """Hold back a ``<think>`` block that may be split across SSE chunks."""

    def __init__(self) -> None:
        self._pending = ""
        self._skipping = False

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._pending += chunk
        out: List[str] = []
        while True:
            if self._skipping:
                end = self._pending.lower().find(_THINK_CLOSE)
                if end < 0:
                    if len(self._pending) > len(_THINK_CLOSE):
                        self._pending = self._pending[-len(_THINK_CLOSE):]
                    break
                self._pending = self._pending[end + len(_THINK_CLOSE):]
                self._skipping = False
                continue
            start = self._pending.lower().find(_THINK_OPEN)
            if start < 0:
                hold = 0
                low = self._pending.lower()
                for i in range(1, len(_THINK_OPEN)):
                    if low.endswith(_THINK_OPEN[:i]):
                        hold = i
                emit = self._pending[:-hold] if hold else self._pending
                self._pending = self._pending[-hold:] if hold else ""
                out.append(emit)
                break
            out.append(self._pending[:start])
            self._pending = self._pending[start + len(_THINK_OPEN):]
            self._skipping = True
        return "".join(out)

    def flush(self) -> str:
        if self._skipping:
            self._pending = ""
            return ""
        text = self._pending
        self._pending = ""
        return text


class _AssembledToolCall:
    def __init__(self, call_id: str, name: str, arguments: str):
        self.id = call_id or "call"
        self.function = type("Fn", (), {"name": name, "arguments": arguments or "{}"})()


class _AssembledMessage:
    def __init__(self, content: str, tool_calls: List[_AssembledToolCall]):
        self.content = content
        self.tool_calls = tool_calls or None

    def model_dump(self) -> dict:
        payload: Dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            payload["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in self.tool_calls
            ]
        return payload


def _message_text(message: Any) -> str:
    """Assistant text from a message or stream delta.

    Some vLLM reasoning-parser configs (e.g. BrainForge/Security@2026.09.30)
    leave ``content`` null and put the whole answer in ``reasoning``.
    """
    if message is None:
        return ""
    for field in ("content", "reasoning_content", "reasoning"):
        value = getattr(message, field, None)
        if isinstance(value, str) and value:
            return value
    return ""


class ImprovedVllmClient(LLMClient):
    def __init__(
        self,
        api_url: str,
        api_key: str,
        model_name: str = None,
        neon_persona: str | None = None,
        model_revision: str | None = None,
        api_username: str | None = None,
        force_stream: bool = False,
        disable_thinking: bool = False,
    ):
        self.api_url = api_url
        self.api_key = api_key
        self.api_username = api_username or None
        self.model_name = model_name
        self.neon_persona = neon_persona
        self.model_revision = model_revision
        # Qwen 3.5 on the large Neon host. Smaller Neon models leave both false.
        self.force_stream = force_stream
        self.disable_thinking = disable_thinking

        client_kwargs: dict = {
            "base_url": f"{api_url}/v1",
            "api_key": api_key or "not-needed",
            "timeout": 90.0,
        }
        if force_stream or disable_thinking:
            # First token can take minutes. Stream, and allow a long read.
            client_kwargs["timeout"] = httpx.Timeout(600.0, connect=10.0)
            client_kwargs["max_retries"] = 0

        if self.api_username:
            # Some Neon endpoints (e.g. BrainForge/Security at 4090-x1-3)
            # require HTTP Basic auth using HANA-style credentials rather
            # than the regular Bearer token. The OpenAI SDK injects its own
            # Authorization: Bearer <api_key> header on every request, so we
            # override it via default_headers to ensure Basic auth wins.
            basic = base64.b64encode(
                f"{self.api_username}:{api_key or ''}".encode("utf-8")
            ).decode("ascii")
            client_kwargs["default_headers"] = {"Authorization": f"Basic {basic}"}

        self.client = AsyncOpenAI(**client_kwargs)
        self.context_manager = get_context_manager()

    def _resolve_model_revision(self) -> str | None:
        if not self.model_name or "@" not in self.model_name:
            return self.model_revision
        _, _, suffix = self.model_name.partition("@")
        return suffix or self.model_revision

    def _resolve_base_model_name(self) -> str:
        if not self.model_name:
            return ""
        return self.model_name.split("@", 1)[0]

    def _build_messages(self, system_prompt: str, context_messages: List[dict]) -> List[dict]:
        """Prepend Neon pile persona system prompt when configured.

        Advisor replies already send a full persona prompt (compact sections +
        role slot hints). The shared CybersecurityExpert pile is an inner-monologue
        prefix ("draft your thinking... you are a helpful cybersecurity expert")
        and made every advisor open by restating the question the same way.
        """
        messages: List[dict] = []
        base_model = self._resolve_base_model_name()
        from app.core.prompt_blender import skip_shared_pile
        advisor_prompt = skip_shared_pile.get() or bool(system_prompt and "### Thought" in system_prompt)
        if base_model and self.neon_persona and not advisor_prompt:
            pile_prompt = get_pile_system_prompt(
                base_model,
                self.neon_persona,
                revision=self._resolve_model_revision(),
            )
            if pile_prompt:
                messages.append({"role": "system", "content": pile_prompt})
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.extend(context_messages)
        return messages

    async def refresh_model(self):
        """Query the vLLM endpoint to discover the currently loaded model."""
        models = await self.client.models.list()
        if not models.data:
            raise ValueError("No models available at the vLLM endpoint")
        self.model_name = models.data[0].id

    async def _completion_kwargs(
        self,
        system_prompt: str,
        context: List[dict],
        temperature: float,
        max_tokens: int,
        response_mime_type: str = None,
        stream: bool = False,
    ) -> dict:
        context_window = self.context_manager.prepare_context_for_llm(
            messages=context,
            system_prompt="",
            llm_provider="vllm",
        )

        logger.debug(f"Context prepared: {len(context_window.messages)} messages, "
                    f"~{context_window.total_tokens} tokens, truncated={context_window.truncated}")

        if not self.model_name:
            await self.refresh_model()

        api_messages = self._build_messages(system_prompt, context_window.messages)

        create_kwargs = dict(
            model=self.model_name,
            messages=api_messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        if response_mime_type == "application/json":
            create_kwargs["response_format"] = {"type": "json_object"}
        self._apply_model_request_fields(create_kwargs, stream=stream)
        return create_kwargs

    def _apply_model_request_fields(self, create_kwargs: dict, *, stream: bool) -> dict:
        """Qwen needs thinking off and a streamed body. Smaller models do not."""
        if stream or self.force_stream:
            create_kwargs["stream"] = True
        if self.disable_thinking:
            extra = dict(create_kwargs.get("extra_body") or {})
            extra["chat_template_kwargs"] = {"enable_thinking": False}
            create_kwargs["extra_body"] = extra
        return create_kwargs

    def _visible_text(self, message: Any) -> str:
        """Qwen's answer is ``content``. ``reasoning_content`` is the trace."""
        if self.disable_thinking:
            value = getattr(message, "content", None)
            return value if isinstance(value, str) else ""
        return _message_text(message)

    async def _create_with_gateway_retry(self, create_kwargs: dict):
        last_error: Optional[APIStatusError] = None
        for attempt in range(_GATEWAY_RETRY_ATTEMPTS):
            try:
                return await self.client.chat.completions.create(**create_kwargs)
            except APIStatusError as exc:
                last_error = exc
                if exc.status_code not in _GATEWAY_RETRY_STATUSES:
                    raise
                if attempt >= _GATEWAY_RETRY_ATTEMPTS - 1:
                    raise
                delay = _retry_after_seconds(exc)
                if delay is None:
                    delay = min(2 ** attempt, 8)
                logger.info(
                    "vLLM gateway status %s; retrying in %.1fs (%s/%s)",
                    exc.status_code,
                    delay,
                    attempt + 1,
                    _GATEWAY_RETRY_ATTEMPTS,
                )
                await asyncio.sleep(delay)
        if last_error is not None:
            raise last_error
        raise RuntimeError("vLLM request failed without a status error")

    async def _close_stream(self, stream: Any) -> None:
        close = getattr(stream, "aclose", None) or getattr(stream, "close", None)
        if close is None:
            return
        try:
            result = close()
            if asyncio.iscoroutine(result):
                await result
        except Exception:
            logger.debug("vLLM stream close failed", exc_info=True)

    async def _assemble_stream_message(self, stream: Any) -> _AssembledMessage:
        parts: List[str] = []
        think = _ThinkStreamFilter() if self.disable_thinking else None
        tools: Dict[int, Dict[str, str]] = {}
        try:
            async for chunk in stream:
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                if delta is None:
                    continue
                piece = self._visible_text(delta)
                if piece:
                    parts.append(think.feed(piece) if think else piece)
                for tc in getattr(delta, "tool_calls", None) or []:
                    idx = getattr(tc, "index", None)
                    slot = tools.setdefault(0 if idx is None else idx, {"id": "", "name": "", "arguments": ""})
                    if getattr(tc, "id", None):
                        slot["id"] = tc.id
                    fn = getattr(tc, "function", None)
                    if fn is None:
                        continue
                    if getattr(fn, "name", None):
                        slot["name"] += fn.name
                    if getattr(fn, "arguments", None):
                        slot["arguments"] += fn.arguments
        finally:
            await self._close_stream(stream)
        text = "".join(parts)
        if think:
            text += think.flush()
        if self.disable_thinking:
            text = strip_think_blocks(text)
        calls = [
            _AssembledToolCall(slot["id"], slot["name"], slot["arguments"])
            for _, slot in sorted(tools.items())
            if slot["name"]
        ]
        return _AssembledMessage(text.strip(), calls)

    async def _create_with_model_retry(self, create_kwargs: dict):
        if self.disable_thinking:
            # A 404 here is the wrong served id. Do not rediscover another model.
            return await self._create_with_gateway_retry(create_kwargs)
        try:
            return await self.client.chat.completions.create(**create_kwargs)
        except APIStatusError as e:
            # Stale model_id in config is common after Neon revisions the
            # loaded checkpoint — rediscover and retry once in-request.
            if e.status_code == 404:
                logger.info(
                    "Model %r not found (404); rediscovering from endpoint",
                    self.model_name,
                )
                await self.refresh_model()
                create_kwargs["model"] = self.model_name
                return await self.client.chat.completions.create(**create_kwargs)
            raise

    async def generate(self, system_prompt: str, context: List[dict],
                       temperature: float, max_tokens: int,
                       response_mime_type: str = None) -> str:
        try:
            create_kwargs = await self._completion_kwargs(
                system_prompt, context, temperature, max_tokens, response_mime_type,
            )
            if self.force_stream:
                stream = await self._create_with_model_retry(create_kwargs)
                message = await self._assemble_stream_message(stream)
                text = (message.content or "").strip()
            else:
                response = await self._create_with_model_retry(create_kwargs)
                text = _message_text(response.choices[0].message).strip()
            return self._clean_response(text)

        except APIConnectionError as e:
            logger.error(f"Unable to connect to vLLM at {self.api_url}")
            return "I'm unable to connect to the AI service. Please ensure the vLLM endpoint is available."
        except APIStatusError as e:
            logger.error(f"vLLM API error: {e.status_code} - {e.message}")
            if e.status_code == 404 and not self.disable_thinking:
                logger.info("Model not found after rediscovery; clearing cached name")
                self.model_name = None
            return "The AI service encountered an error. Please try again."
        except Exception as e:
            logger.error(f"Unexpected error in vLLM client: {str(e)}")
            return "I encountered an unexpected error. Please try again."

    async def generate_stream(
        self,
        system_prompt: str,
        context: List[dict],
        temperature: float,
        max_tokens: int,
        response_mime_type: str = None,
    ) -> AsyncIterator[str]:
        try:
            create_kwargs = await self._completion_kwargs(
                system_prompt, context, temperature, max_tokens,
                response_mime_type, stream=True,
            )
            stream = await self._create_with_model_retry(create_kwargs)
            think = _ThinkStreamFilter() if self.disable_thinking else None
            try:
                async for chunk in stream:
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    text = self._visible_text(delta)
                    if think and text:
                        text = think.feed(text)
                    if text:
                        yield text
                if think:
                    tail = think.flush()
                    if tail:
                        yield tail
            finally:
                await self._close_stream(stream)
        except APIConnectionError:
            logger.error(f"Unable to connect to vLLM at {self.api_url}")
            raise
        except APIStatusError as e:
            logger.error(f"vLLM API error: {e.status_code} - {e.message}")
            if e.status_code == 404 and not self.disable_thinking:
                logger.info("Model not found after rediscovery; clearing cached name")
                self.model_name = None
            raise
        except Exception as e:
            logger.error(f"Unexpected error in vLLM stream: {str(e)}")
            raise

    # ------------------------------------------------------------------
    # Tool-calling support (OpenAI-compatible format)
    # ------------------------------------------------------------------

    _MAX_TOOL_ROUNDS = 5

    async def generate_with_tools(
        self,
        system_prompt: str,
        user_message: str,
        tool_definitions: Optional[List[Dict[str, Any]]] = None,
        tool_executor: Optional[Callable] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> ToolCallResult:
        """OpenAI-compatible tool-calling loop for vLLM.

        Tool definitions are expected in OpenAI format (as returned by the
        tool registry).  Loops through the standard tool-call protocol
        until the model produces a plain text response:

            request → detect tool_calls → execute all → feed results
            back → repeat (up to ``_MAX_TOOL_ROUNDS`` rounds).

        All tool calls in a single response are executed before the next
        round, so multi-tool queries (e.g. "compare professor A vs B")
        work correctly.
        """
        if not self.model_name:
            await self.refresh_model()

        messages: List[Dict[str, Any]] = self._build_messages(
            system_prompt,
            [{"role": "user", "content": user_message}],
        )

        openai_tools = tool_definitions or []

        all_tool_calls: List[ToolCallInfo] = []

        try:
            choice = None
            for _round in range(self._MAX_TOOL_ROUNDS):
                create_kwargs = dict(
                    model=self.model_name,
                    messages=messages,
                    tools=openai_tools or None,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                self._apply_model_request_fields(create_kwargs, stream=False)
                if self.force_stream:
                    stream = await self._create_with_model_retry(create_kwargs)
                    choice = await self._assemble_stream_message(stream)
                else:
                    response = await self.client.chat.completions.create(**create_kwargs)
                    choice = response.choices[0].message

                if not choice.tool_calls:
                    return ToolCallResult(
                        text=_message_text(choice),
                        used_tool=bool(all_tool_calls),
                        tool_name=all_tool_calls[0].name if all_tool_calls else None,
                        tool_args=all_tool_calls[0].args if all_tool_calls else {},
                        tool_calls_made=all_tool_calls,
                    )

                messages.append(choice.model_dump())

                for tc in choice.tool_calls:
                    fn_name = tc.function.name
                    fn_args = json.loads(tc.function.arguments)
                    logger.info("vLLM requested tool call: %s(%s)", fn_name, fn_args)
                    all_tool_calls.append(ToolCallInfo(name=fn_name, args=fn_args))

                    try:
                        tool_result = await tool_executor(name=fn_name, **fn_args)
                    except Exception as exc:
                        logger.error("Tool %s failed: %s", fn_name, exc)
                        tool_result = {"error": str(exc)}

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_result),
                    })

            logger.warning(
                "Tool-calling loop exhausted after %d rounds", self._MAX_TOOL_ROUNDS,
            )
            last_content = _message_text(choice) if choice is not None else ""
            return ToolCallResult(
                text=last_content or "I was unable to finish looking that up. Please try again.",
                used_tool=bool(all_tool_calls),
                tool_name=all_tool_calls[0].name if all_tool_calls else None,
                tool_args=all_tool_calls[0].args if all_tool_calls else {},
                tool_calls_made=all_tool_calls,
            )

        except APIConnectionError:
            logger.error("Unable to connect to vLLM at %s", self.api_url)
            return ToolCallResult(
                text="I'm unable to connect to the AI service. Please ensure the vLLM endpoint is available.",
                used_tool=False,
            )
        except APIStatusError as e:
            logger.error("vLLM tool-call API error: %s - %s", e.status_code, e.message)
            if e.status_code == 404 and not self.disable_thinking:
                self.model_name = None
            return ToolCallResult(
                text="The AI service encountered an error. Please try again.",
                used_tool=False,
            )
        except Exception as e:
            logger.error("Unexpected error in vLLM tool-calling: %s", e)
            return ToolCallResult(
                text="I encountered an unexpected error. Please try again.",
                used_tool=False,
            )


