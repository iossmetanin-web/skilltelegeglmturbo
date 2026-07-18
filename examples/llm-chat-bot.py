"""
LLM Chat Bot — A complete, production-ready LLM-powered Telegram bot.

Architecture overview:
  - LLMProvider protocol — abstract interface for any LLM backend
  - OpenAIProvider — concrete implementation with streaming support
  - ConversationMemory — sliding-window message history per user
  - SystemPromptManager — loads and templates system prompts
  - Tool calling — define a tool, the LLM requests it, bot executes and returns
  - /new command — resets conversation context
  - Streaming responses — shows "typing" action, edits message as chunks arrive
  - Error handling with configurable retry

Dependencies: openai, aiogram 3.x
"""

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import ChatAction, Message
from openai import AsyncOpenAI

logging.basicConfig(level=logging.INFO, format="%(name)s | %(message)s")
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_MODEL: str = "gpt-4o"
MAX_CONVERSATION_TURNS: int = 20  # Sliding window size (message pairs)
MAX_RETRY_ATTEMPTS: int = 3
RETRY_BACKOFF_BASE: float = 1.5

# ---------------------------------------------------------------------------
# Domain types
# ---------------------------------------------------------------------------


@dataclass
class ChatMessage:
    """A single message in the conversation history."""

    role: str  # "system", "user", "assistant", "tool"
    content: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


@dataclass
class ToolDefinition:
    """Describes a tool that the LLM can invoke."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class ToolCall:
    """A tool call requested by the LLM."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ToolResult:
    """Result of executing a tool call."""

    tool_call_id: str
    content: str
    name: str


# ---------------------------------------------------------------------------
# LLM Provider abstraction (Protocol)
# ---------------------------------------------------------------------------


class LLMProvider(ABC):
    """Abstract base class for LLM providers.

    Implement this interface to support different backends
    (OpenAI, Anthropic, local models, etc.).
    """

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        """Send messages and return a complete response string."""
        ...

    @abstractmethod
    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncIterator[str]:
        """Yield response chunks as they arrive."""
        ...

    @abstractmethod
    async def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        model: str,
        tools: list[dict[str, Any]],
        temperature: float = 0.7,
    ) -> tuple[Optional[str], list[ToolCall]]:
        """Send messages with tool definitions. Returns (text, tool_calls)."""
        ...


# ---------------------------------------------------------------------------
# OpenAI implementation with streaming and tool calling
# ---------------------------------------------------------------------------


class OpenAIProvider(LLMProvider):
    """OpenAI-compatible LLM provider supporting streaming and function calling."""

    def __init__(self, api_key: str, base_url: Optional[str] = None) -> None:
        kwargs: dict[str, Any] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = AsyncOpenAI(**kwargs)

    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        """Non-streaming chat completion."""
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
        response = await self._client.chat.completions.create(**kwargs)
        return response.choices[0].message.content or ""

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncIterator[str]:
        """Streaming chat completion that yields content deltas."""
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if tools:
            kwargs["tools"] = tools

        stream = await self._client.chat.completions.create(**kwargs)
        async for chunk in stream:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content

    async def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        model: str,
        tools: list[dict[str, Any]],
        temperature: float = 0.7,
    ) -> tuple[Optional[str], list[ToolCall]]:
        """Chat completion that may trigger tool calls."""
        response = await self._client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            temperature=temperature,
        )

        choice = response.choices[0]
        text = choice.message.content

        tool_calls: list[ToolCall] = []
        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                tool_calls.append(
                    ToolCall(
                        id=tc.id,
                        name=tc.function.name,
                        arguments=json.loads(tc.function.arguments),
                    )
                )

        return text, tool_calls


# ---------------------------------------------------------------------------
# Conversation memory with sliding window
# ---------------------------------------------------------------------------


class ConversationMemory:
    """Manages per-user conversation history with a sliding window.

    The window tracks the most recent N message pairs (user + assistant).
    System prompts are always preserved at the start.
    """

    def __init__(self, max_turns: int = MAX_CONVERSATION_TURNS) -> None:
        self._max_turns = max_turns
        self._histories: dict[int, deque[ChatMessage]] = {}

    def _get_history(self, user_id: int) -> deque[ChatMessage]:
        if user_id not in self._histories:
            self._histories[user_id] = deque(maxlen=self._max_turns * 2)
        return self._histories[user_id]

    def add_message(self, user_id: int, role: str, content: str, **kwargs: Any) -> None:
        """Append a message to the user's conversation history."""
        history = self._get_history(user_id)
        history.append(ChatMessage(role=role, content=content, **kwargs))

    def add_tool_result(self, user_id: int, result: ToolResult) -> None:
        """Append a tool result message to the conversation."""
        self.add_message(
            user_id=user_id,
            role="tool",
            content=result.content,
            tool_call_id=result.tool_call_id,
            name=result.name,
        )

    def get_messages(self, user_id: int) -> list[dict[str, str]]:
        """Return the full message list for API submission (no tool messages)."""
        history = self._get_history(user_id)
        messages: list[dict[str, str]] = []
        for msg in history:
            if msg.role == "tool":
                continue
            messages.append({"role": msg.role, "content": msg.content})
        return messages

    def get_messages_with_tools(self, user_id: int) -> list[dict[str, Any]]:
        """Return messages including tool-related messages for tool-calling flow."""
        history = self._get_history(user_id)
        messages: list[dict[str, Any]] = []
        for msg in history:
            entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.tool_call_id:
                entry["tool_call_id"] = msg.tool_call_id
            if msg.name:
                entry["name"] = msg.name
            messages.append(entry)
        return messages

    def clear(self, user_id: int) -> None:
        """Wipe the conversation history for a user."""
        self._histories.pop(user_id, None)


# ---------------------------------------------------------------------------
# System prompt management
# ---------------------------------------------------------------------------


class SystemPromptManager:
    """Manages system prompts with template variable substitution."""

    def __init__(self) -> None:
        self._prompts: dict[str, str] = {
            "default": (
                "You are a helpful, knowledgeable assistant inside Telegram. "
                "Keep responses concise and well-formatted. Use markdown where appropriate. "
                "Current date: {date}."
            ),
            "coder": (
                "You are an expert software engineer assistant. "
                "Provide clean, well-commented code. Explain your reasoning. "
                "Current date: {date}."
            ),
        }

    def get(self, prompt_name: str = "default", **variables: str) -> str:
        """Retrieve a system prompt with variables substituted."""
        template = self._prompts.get(prompt_name, self._prompts["default"])
        return template.format(**variables)

    def register(self, name: str, template: str) -> None:
        """Add or override a system prompt template."""
        self._prompts[name] = template


# ---------------------------------------------------------------------------
# Tool definitions and execution
# ---------------------------------------------------------------------------

WEATHER_TOOL = ToolDefinition(
    name="get_weather",
    description="Get the current weather for a given city.",
    parameters={
        "type": "object",
        "properties": {
            "city": {
                "type": "string",
                "description": "The city name, e.g. 'Tokyo' or 'New York'",
            }
        },
        "required": ["city"],
    },
)

AVAILABLE_TOOLS: list[ToolDefinition] = [WEATHER_TOOL]


async def execute_tool(tool_call: ToolCall) -> ToolResult:
    """Execute a tool call and return the result. Replace with real implementations."""
    if tool_call.name == "get_weather":
        city = tool_call.arguments.get("city", "Unknown")
        # Stub: in production, call a real weather API
        return ToolResult(
            tool_call_id=tool_call.id,
            content=f"The weather in {city} is currently sunny, 22°C with light winds.",
            name=tool_call.name,
        )

    return ToolResult(
        tool_call_id=tool_call.id,
        content=f"Unknown tool: {tool_call.name}",
        name=tool_call.name,
    )


# ---------------------------------------------------------------------------
# Chat service — orchestrates LLM calls, memory, tools, and retries
# ---------------------------------------------------------------------------


class ChatService:
    """Core service that coordinates LLM interaction, memory, and tool calls."""

    def __init__(
        self,
        provider: LLMProvider,
        memory: ConversationMemory,
        prompt_manager: SystemPromptManager,
    ) -> None:
        self._provider = provider
        self._memory = memory
        self._prompt_manager = prompt_manager
        self._model = DEFAULT_MODEL

    async def process_message(
        self, user_id: int, user_text: str
    ) -> AsyncIterator[str]:
        """Process a user message and yield streaming response chunks.

        Handles the full tool-calling loop: if the LLM requests a tool,
        the tool is executed and the result is fed back for a final response.
        """
        # Ensure system prompt is present
        if not self._memory.get_messages(user_id):
            system_prompt = self._prompt_manager.get(
                "default",
                date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            )
            self._memory.add_message(user_id, "system", system_prompt)

        self._memory.add_message(user_id, "user", user_text)

        # Convert tools to OpenAI function-calling format
        tool_specs = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in AVAILABLE_TOOLS
        ]

        # First call: check if the model wants to use tools
        messages = self._memory.get_messages_with_tools(user_id)
        text_response, tool_calls = await self._provider.chat_with_tools(
            messages=messages,
            model=self._model,
            tools=tool_specs,
        )

        # If tool calls were requested, execute them and get the final response
        if tool_calls:
            # Store assistant message with tool calls in memory
            tool_calls_dicts = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                }
                for tc in tool_calls
            ]
            self._memory._get_history(user_id).append(
                ChatMessage(role="assistant", content=text_response or "")
            )

            for tc in tool_calls:
                result = await execute_tool(tc)
                self._memory.add_tool_result(user_id, result)

            # Second call with tool results — stream the final response
            final_messages = self._memory.get_messages(user_id)
            accumulated = []
            async for chunk in self._provider.chat_stream(
                messages=final_messages,
                model=self._model,
            ):
                accumulated.append(chunk)
                yield chunk

            self._memory.add_message(user_id, "assistant", "".join(accumulated))
            return

        # No tool calls — stream the direct response
        if text_response:
            self._memory.add_message(user_id, "assistant", text_response)
            # Simulate streaming by yielding the full response
            for char in text_response:
                yield char
            return

        # Fallback: non-streaming call
        async for chunk in self._provider.chat_stream(
            messages=messages,
            model=self._model,
        ):
            yield chunk

    async def reset(self, user_id: int) -> None:
        """Clear conversation history for a user."""
        self._memory.clear(user_id)

    async def process_with_retry(
        self, user_id: int, user_text: str, max_retries: int = MAX_RETRY_ATTEMPTS
    ) -> AsyncIterator[str]:
        """Wrap process_message with exponential backoff retry logic."""
        for attempt in range(1, max_retries + 1):
            try:
                async for chunk in self.process_message(user_id, user_text):
                    yield chunk
                return
            except Exception as exc:
                logger.warning(
                    "LLM call failed (attempt %d/%d): %s",
                    attempt,
                    max_retries,
                    exc,
                )
                if attempt == max_retries:
                    yield "⚠️ Sorry, I'm having trouble responding right now. Please try again later."
                    return
                backoff = RETRY_BACKOFF_BASE ** attempt
                await asyncio.sleep(backoff)


# ---------------------------------------------------------------------------
# Bot handlers
# ---------------------------------------------------------------------------

chat_router = Router()


@chat_router.message(F.text == "/new")
async def cmd_new(message: Message, chat_service: ChatService) -> None:
    """Reset the conversation context for this user."""
    await chat_service.reset(message.from_user.id)
    await message.answer("🧹 Conversation history cleared. Starting fresh!")


@chat_router.message(F.text)
async def handle_chat(message: Message, bot: Bot, chat_service: ChatService) -> None:
    """Process a regular text message with the LLM and stream the response."""
    user_text = message.text.strip()
    if not user_text:
        return

    # Show typing indicator
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    # Send an initial placeholder message that we'll edit as chunks arrive
    response_msg = await message.reply("⏳ Thinking...")

    full_response: list[str] = []
    edit_interval = 3  # Edit message every N chunks to avoid rate limits
    chunk_count = 0

    async for chunk in chat_service.process_with_retry(message.from_user.id, user_text):
        full_response.append(chunk)
        chunk_count += 1

        if chunk_count % edit_interval == 0:
            # Update typing status to keep it active during long responses
            await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
            current_text = "".join(full_response)
            if len(current_text) > 4000:
                current_text = current_text[:4000] + "\n\n... (truncated)"
            try:
                await response_msg.edit_text(current_text)
            except Exception:
                pass  # Message content hasn't changed or edit window expired

    # Final edit with complete response
    final_text = "".join(full_response)
    if not final_text:
        final_text = "🤔 I couldn't generate a response. Please try again."

    if len(final_text) > 4096:
        # Split long messages
        parts = [final_text[i : i + 4096] for i in range(0, len(final_text), 4096)]
        await response_msg.edit_text(parts[0])
        for part in parts[1:]:
            await message.answer(part)
    else:
        try:
            await response_msg.edit_text(final_text)
        except Exception:
            await message.answer(final_text)


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------


def create_chat_service(api_key: str) -> ChatService:
    """Factory that wires up the chat service with all its dependencies."""
    provider = OpenAIProvider(api_key=api_key)
    memory = ConversationMemory(max_turns=MAX_CONVERSATION_TURNS)
    prompt_manager = SystemPromptManager()
    return ChatService(provider=provider, memory=memory, prompt_manager=prompt_manager)


async def main() -> None:
    """Application entry point."""
    import os

    api_key = os.environ.get("OPENAI_API_KEY", "sk-placeholder")
    chat_service = create_chat_service(api_key)

    dp = Dispatcher()
    # In production, use Dishka to inject chat_service into handlers
    dp.message.middleware(lambda call, *a, **kw: _inject_chat_service(call, *a, chat_service=chat_service, **kw))

    dp.include_router(chat_router)

    logger.info("LLM chat bot configured with streaming and tool calling")

    # In production:
    # bot = Bot(token=os.environ["BOT_TOKEN"])
    # await dp.start_polling(bot)


async def _inject_chat_service(handler, event, data, chat_service):
    """Simple middleware to inject chat_service into handler data."""
    data["chat_service"] = chat_service
    return await handler(event, data)


if __name__ == "__main__":
    asyncio.run(main())