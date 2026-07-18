# LLM Integration Architecture for Telegram Bots

> Provider abstraction, streaming, memory management, tool calling, prompt management, and cost optimization.

---

## 1. High-Level Architecture

```mermaid
flowchart LR
    TG[Telegram Update] --> H[Handler]
    H --> SM[Service Layer]
    SM --> PA[Provider Abstraction]
    PA --> OAI[OpenAI]
    PA --> ANT[Anthropic]
    PA --> ORT[OpenRouter]
    PA --> LOC[Local LLM]
    SM --> DB[(Conversation Memory)]
    SM --> CACHE[(Prompt Cache)]
    PA --> STREAM[Streaming Response]
    STREAM --> EDIT[editMessageText loop]
```

---

## 2. Provider Abstraction Protocol

Define a protocol that all LLM providers implement. This enables swapping providers without changing business logic.

```python
from typing import Protocol, AsyncIterator, runtime_checkable
from pydantic import BaseModel

class LLMMessage(BaseModel):
    role: str  # "system", "user", "assistant", "tool"
    content: str

class LLMResponse(BaseModel):
    content: str
    model: str
    usage: TokenUsage
    finish_reason: str | None = None

class TokenUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int

@runtime_checkable
class LLMProvider(Protocol):
    """Contract every LLM provider must fulfill."""

    async def complete(
        self,
        messages: list[LLMMessage],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        tools: list[dict] | None = None,
    ) -> LLMResponse: ...

    async def stream(
        self,
        messages: list[LLMMessage],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        tools: list[dict] | None = None,
    ) -> AsyncIterator[str]: ...

    @property
    def name(self) -> str: ...

    async def count_tokens(self, text: str, model: str | None = None) -> int: ...
```

---

## 3. Multi-Provider Implementation

### 3.1 OpenAI Provider

```python
import openai
from openai import AsyncOpenAI

class OpenAIProvider:
    def __init__(self, api_key: str, default_model: str = "gpt-4o"):
        self.client = AsyncOpenAI(api_key=api_key)
        self.default_model = default_model
        self.name = "openai"

    async def complete(self, messages, model=None, temperature=0.7,
                       max_tokens=4096, tools=None) -> LLMResponse:
        kwargs = {
            "model": model or self.default_model,
            "messages": [m.model_dump() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = tools

        response = await self.client.chat.completions.create(**kwargs)
        choice = response.choices[0]

        return LLMResponse(
            content=choice.message.content or "",
            model=response.model,
            usage=TokenUsage(**response.usage.model_dump()),
            finish_reason=choice.finish_reason,
        )

    async def stream(self, messages, model=None, temperature=0.7,
                     max_tokens=4096, tools=None) -> AsyncIterator[str]:
        response = await self.client.chat.completions.create(
            model=model or self.default_model,
            messages=[m.model_dump() for m in messages],
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        async for chunk in response:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content
```

### 3.2 Anthropic Provider

```python
import anthropic

class AnthropicProvider:
    def __init__(self, api_key: str, default_model: str = "claude-sonnet-4-20250514"):
        self.client = anthropic.AsyncAnthropic(api_key=api_key)
        self.default_model = default_model
        self.name = "anthropic"

    async def complete(self, messages, model=None, temperature=0.7,
                       max_tokens=4096, tools=None) -> LLMResponse:
        # Anthropic separates system messages from the messages array
        system_msg = ""
        api_messages = []
        for m in messages:
            if m.role == "system":
                system_msg += m.content + "\n"
            else:
                api_messages.append({"role": m.role, "content": m.content})

        kwargs = {
            "model": model or self.default_model,
            "messages": api_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if system_msg:
            kwargs["system"] = system_msg.strip()

        response = await self.client.messages.create(**kwargs)
        content = "".join(block.text for block in response.content if hasattr(block, "text"))

        return LLMResponse(
            content=content,
            model=response.model,
            usage=TokenUsage(
                prompt_tokens=response.usage.input_tokens,
                completion_tokens=response.usage.output_tokens,
                total_tokens=response.usage.input_tokens + response.usage.output_tokens,
            ),
            finish_reason=response.stop_reason,
        )
```

### 3.3 Provider Registry

```python
class LLMProviderRegistry:
    def __init__(self):
        self._providers: dict[str, LLMProvider] = {}

    def register(self, provider: LLMProvider):
        self._providers[provider.name] = provider

    def get(self, name: str) -> LLMProvider:
        if name not in self._providers:
            raise ValueError(f"Unknown provider: {name}. Available: {list(self._providers)}")
        return self._providers[name]

    @property
    def available(self) -> list[str]:
        return list(self._providers.keys())

# Initialization
registry = LLMProviderRegistry()
registry.register(OpenAIProvider(api_key=settings.OPENAI_API_KEY))
registry.register(AnthropicProvider(api_key=settings.ANTHROPIC_API_KEY))
registry.register(OpenRouterProvider(api_key=settings.OPENROUTER_API_KEY))
```

---

## 4. Streaming Responses in Telegram

Telegram's `editMessageText` has rate limits. Use an accumulator + interval-based editing.

```python
import asyncio

class TelegramStreamingClient:
    """Stream LLM responses by editing a message at fixed intervals."""

    def __init__(self, bot: Bot, edit_interval: float = 0.8):
        self.bot = bot
        self.edit_interval = edit_interval

    async def stream_to_chat(
        self,
        chat_id: int,
        message_stream: AsyncIterator[str],
        initial_message: str = "⏳ Thinking...",
    ) -> str:
        # Send initial message
        msg = await self.bot.send_message(chat_id, initial_message)
        full_text = ""
        last_edit_time = 0.0
        edit_task = None

        async for chunk in message_stream:
            full_text += chunk
            now = time.time()

            if now - last_edit_time >= self.edit_interval:
                last_edit_time = now
                # Edit in background, don't block the stream
                if len(full_text) <= 4096:
                    truncated = full_text if len(full_text) <= 4000 else full_text[:3997] + "..."
                    try:
                        await self.bot.edit_message_text(
                            text=truncated,
                            chat_id=chat_id,
                            message_id=msg.message_id,
                        )
                    except Exception:
                        pass  # Rate limited or message unchanged

        # Final edit with complete text
        if full_text:
            display = full_text[:4096]
            try:
                await self.bot.edit_message_text(
                    text=display, chat_id=chat_id, message_id=msg.message_id,
                )
            except Exception:
                pass

        return full_text
```

---

## 5. Conversation Memory Management

### 5.1 Sliding Window

Keep the last N messages. Simple and predictable token usage.

```python
class SlidingWindowMemory:
    def __init__(self, max_messages: int = 20):
        self.max_messages = max_messages

    def build_messages(
        self,
        system_prompt: str,
        history: list[dict],  # From DB: [{role, content, created_at}]
        user_message: str,
    ) -> list[LLMMessage]:
        messages = [LLMMessage(role="system", content=system_prompt)]

        # Take last N entries
        recent = history[-self.max_messages:]
        for entry in recent:
            messages.append(LLMMessage(role=entry["role"], content=entry["content"]))

        messages.append(LLMMessage(role="user", content=user_message))
        return messages
```

### 5.2 Summarization Memory

Summarize old messages to fit more conversation within token limits.

```python
class SummarizationMemory:
    def __init__(self, provider: LLMProvider, max_recent: int = 10,
                 summary_token_limit: int = 500):
        self.provider = provider
        self.max_recent = max_recent
        self.summary_token_limit = summary_token_limit

    async def build_messages(
        self,
        system_prompt: str,
        history: list[dict],
        user_message: str,
        existing_summary: str | None = None,
    ) -> tuple[list[LLMMessage], str | None]:
        messages = []

        # System prompt + context summary
        if existing_summary:
            system_with_context = f"{system_prompt}\n\nPrevious conversation summary:\n{existing_summary}"
        else:
            system_with_context = system_prompt

        messages.append(LLMMessage(role="system", content=system_with_context))

        # Recent messages (unsummarized)
        recent = history[-self.max_recent:]
        for entry in recent:
            messages.append(LLMMessage(role=entry["role"], content=entry["content"]))

        messages.append(LLMMessage(role="user", content=user_message))

        # Trigger summarization if history is growing large
        new_summary = existing_summary
        if len(history) > self.max_recent * 2 and len(history) % 10 == 0:
            new_summary = await self._summarize(history[:-self.max_recent])

        return messages, new_summary

    async def _summarize(self, old_messages: list[dict]) -> str:
        conversation = "\n".join(
            f"{m['role']}: {m['content']}" for m in old_messages
        )
        response = await self.provider.complete([
            LLMMessage(role="system", content="Summarize this conversation in 2-3 sentences. Keep key facts and decisions."),
            LLMMessage(role="user", content=conversation),
        ], max_tokens=self.summary_token_limit)
        return response.content
```

### Memory Strategy Comparison

| Strategy | Token Usage | Context Quality | Complexity |
|----------|------------|-----------------|------------|
| Sliding window | Predictable, bounded | Loses old context | Low |
| Summarization | Variable, lower average | Retains key facts | Medium |
| Token-budget sliding | Strictly bounded | Good for short convos | Low |
| Hybrid (summarize + recent) | Optimized | Best quality | High |

---

## 6. Tool Calling Patterns

### 6.1 Tool Definition

```python
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": "Search the knowledge base for relevant documents",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "limit": {"type": "integer", "description": "Max results", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": "Create a task for the user",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "priority": {"type": "string", "enum": ["low", "medium", "high"]},
                },
                "required": ["title"],
            },
        },
    },
]
```

### 6.2 Tool Execution Loop

```python
class ToolExecutor:
    def __init__(self, tools_map: dict[str, Callable]):
        self.tools_map = tools_map

    async def execute(self, tool_name: str, arguments: dict) -> str:
        if tool_name not in self.tools_map:
            return f"Error: Unknown tool '{tool_name}'"
        try:
            result = await self.tools_map[tool_name](**arguments)
            return json.dumps(result) if not isinstance(result, str) else result
        except Exception as e:
            return f"Error executing {tool_name}: {e}"

class AgentLoop:
    def __init__(self, provider: LLMProvider, tool_executor: ToolExecutor, max_rounds: int = 5):
        self.provider = provider
        self.tool_executor = tool_executor
        self.max_rounds = max_rounds

    async def run(self, messages: list[LLMMessage], tools: list[dict]) -> LLMResponse:
        for _ in range(self.max_rounds):
            response = await self.provider.complete(messages, tools=tools)

            if response.finish_reason != "tool_calls":
                return response

            # Process tool calls from the response
            for tool_call in response.tool_calls:
                fn = tool_call.function
                result = await self.tool_executor.execute(fn.name, json.loads(fn.arguments))

                messages.append(LLMMessage(
                    role="tool",
                    content=result,
                    tool_call_id=tool_call.id,
                ))

        return response  # Return last response even if max rounds hit
```

---

## 7. Prompt Management

### 7.1 Prompt Template System

```python
class PromptManager:
    def __init__(self, templates_dir: str = "prompts"):
        self._templates: dict[str, str] = {}
        self._load_templates(templates_dir)

    def _load_templates(self, directory: str):
        for path in Path(directory).glob("**/*.txt"):
            key = path.stem
            self._templates[key] = path.read_text()

    def render(self, template_name: str, **kwargs) -> str:
        template = self._templates.get(template_name)
        if not template:
            raise ValueError(f"Template '{template_name}' not found")
        return template.format(**kwargs)

# Usage in service:
prompt = prompt_manager.render(
    "assistant_system",
    bot_name="CodeHelper",
    capabilities="code review, debugging, explanation",
    date=datetime.now().strftime("%Y-%m-%d"),
)
```

### 7.2 Prompt Directory Structure

```
prompts/
├── assistant_system.txt
├── summarizer.txt
├── code_review.txt
└── admin/
    └── analytics.txt
```

---

## 8. Token Tracking & Cost Optimization

```python
class TokenTracker:
    """Track token usage per user and globally."""

    def __init__(self, redis: Redis):
        self.redis = redis
        self.prices: dict[str, float] = {
            "gpt-4o": 0.005 / 1000,       # per input token
            "gpt-4o-mini": 0.00015 / 1000,
            "claude-sonnet-4-20250514": 0.003 / 1000,
        }

    async def record_usage(self, user_id: int, model: str, usage: TokenUsage):
        key = f"tokens:{user_id}:{datetime.utcnow().strftime('%Y-%m-%d')}"
        await self.redis.hincrby(key, "prompt_tokens", usage.prompt_tokens)
        await self.redis.hincrby(key, "completion_tokens", usage.completion_tokens)
        await self.redis.hincrby(key, "requests", 1)
        await self.redis.expire(key, 86400 * 90)  # 90 day TTL

    async def get_daily_usage(self, user_id: int) -> dict:
        key = f"tokens:{user_id}:{datetime.utcnow().strftime('%Y-%m-%d')}"
        return await self.redis.hgetall(key) or {}

    def estimate_cost(self, model: str, usage: TokenUsage) -> float:
        price = self.prices.get(model, 0.01 / 1000)
        return (usage.prompt_tokens + usage.completion_tokens) * price
```

### Cost Optimization Checklist

| Technique | Impact | Effort |
|-----------|--------|--------|
| Use `gpt-4o-mini` for simple queries | 10x cheaper | Low — route by complexity |
| Sliding window memory | Reduces prompt size | Low |
| Summarization | Reduces old context tokens | Medium |
| Prompt caching (OpenAI) | 50% discount on cached prompts | Low |
| Pre-filter tool results | Fewer tokens in tool responses | Low |
| Set `max_tokens` realistically | Prevents unnecessary generation | Low |
| Batch non-urgent queries | Cost sharing, rate limit relief | High |

---

## 9. Service Layer Integration

```python
class ChatService:
    def __init__(
        self,
        provider_registry: LLMProviderRegistry,
        memory: SummarizationMemory,
        token_tracker: TokenTracker,
        prompt_manager: PromptManager,
    ):
        self.registry = provider_registry
        self.memory = memory
        self.tracker = token_tracker
        self.prompts = prompt_manager

    async def chat(
        self,
        user_id: int,
        message: str,
        provider_name: str = "openai",
        model: str | None = None,
    ) -> str:
        provider = self.registry.get(provider_name)
        system_prompt = self.prompts.render("assistant_system")

        # Load conversation history from DB
        history = await self._get_history(user_id)

        # Build messages with memory strategy
        messages, new_summary = await self.memory.build_messages(
            system_prompt=system_prompt,
            history=history,
            user_message=message,
        )

        # Call LLM
        response = await provider.complete(messages, model=model)

        # Persist
        await self._save_message(user_id, "user", message)
        await self._save_message(user_id, "assistant", response.content)
        if new_summary:
            await self._save_summary(user_id, new_summary)

        # Track usage
        await self.tracker.record_usage(user_id, response.model, response.usage)

        return response.content
```