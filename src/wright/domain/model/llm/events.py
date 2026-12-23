"""
ReAct 事件类型定义（传输层与展示层之间的"中间结构"）

设计动机：
    LLM 的内容可能"逐 token 到达"（流式），也可能"一次性到达"（非流式）。
    我们不希望这种差异泄漏到主循环和展示层。

    解法：让传输层 call_llm 统一吐出下面这组事件，展示层只管消费事件。
    - 流式：边收 chunk 边 yield XxxDelta，最后 yield 一个 XxxDone
    - 非流式：不发 Delta，直接 yield 一个 Done（携带完整内容）

    这样实时打印靠 Delta，完整内容靠 Done，两边职责清清楚楚。
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ReasoningDelta:
    """一段实时到达的推理内容（逐 token）。仅流式场景产生。"""

    piece: str


@dataclass
class ContentDelta:
    """一段实时到达的正式回复内容（逐 token）。仅流式场景产生。"""

    piece: str


@dataclass
class ContentDone:
    """本轮回复结束，携带正文与原生工具调用。

    无论流式还是非流式，每一轮 LLM 调用都必定以一个 ContentDone 收尾。
    """

    content: str
    reasoning: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    # Opaque provider continuation data (currently Responses output items).
    # It is persisted with the assistant record but never rendered to users.
    provider_state: dict[str, Any] = field(default_factory=dict)
    # How long the model streamed reasoning before its answer or tool calls, when it did.
    reasoning_ms: int | None = None
    # Where the request behind this reply was logged, when it was.
    request_id: str = ""

@dataclass
class UsageEvent:
    """本轮的 token 用量信息（流式时通常在最后一个 chunk 里）。

    ``cost_usd`` 由知道模型和价格表的 provider 填写；None 表示这次请求没有已知价格。
    """

    usage: Any
    cost_usd: float | None = None



@dataclass
class ModelWaiting:
    """暂时没有新内容。消费方借它检查是否要停止；不关心的可以忽略。"""


@dataclass
class ModelRetry:
    """上一次请求在产生任何内容之前失败，``wait_seconds`` 秒后开始第 ``attempt`` 次。"""

    error: Exception
    wait_seconds: float
    attempt: int
    attempts: int


# 所有事件的联合类型，方便类型标注与 isinstance 判断
LLMEvent = ReasoningDelta | ContentDelta | ContentDone | UsageEvent | ModelWaiting | ModelRetry
