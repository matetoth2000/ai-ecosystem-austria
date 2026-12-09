"""Luna Batch cost estimates and usage-based costs."""


def batch_cost(input_tokens: int, output_tokens: int, config: dict) -> tuple[float, float]:
    price = config["pricing"]
    long = input_tokens > price["long_context_input_threshold"]
    input_rate = price["input_per_million"] * 0.5 * (price["long_context_input_multiplier"] if long else 1)
    output_rate = price["output_per_million"] * 0.5 * (price["long_context_output_multiplier"] if long else 1)
    return input_tokens * input_rate / 1_000_000, output_tokens * output_rate / 1_000_000


def usage_cost(usage: dict, *, write_multiplier: float = 1.25) -> dict:
    incoming = usage["input_tokens"]
    detail = usage.get("input_tokens_details") or {}
    cached = detail.get("cached_tokens", 0)
    written = detail.get("cache_write_tokens", 0)
    ordinary = incoming - cached - written
    output = usage["output_tokens"]
    reasoning = (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0)
    if min(incoming, cached, written, ordinary, output, reasoning) < 0 or reasoning > output:
        raise ValueError("Invalid token usage breakdown")
    if usage.get("total_tokens") is not None and usage["total_tokens"] != incoming + output:
        raise ValueError("Input/output total-token arithmetic mismatch")
    if detail.get("cache_write_tokens_details"):
        lifetime = detail["cache_write_tokens_details"]
        if lifetime.get("ttl_12h_tokens", 0):
            raise ValueError("12-hour cache writes require separate pricing")
        if lifetime.get("ttl_30m_tokens", 0) != written:
            raise ValueError("Cache-write lifetime breakdown mismatch")
    long = incoming > 272000
    input_factor = 2 if long else 1
    output_factor = 1.5 if long else 1
    ordinary_cost = ordinary * 0.05 * input_factor / 1_000_000
    cached_cost = cached * 0.005 * input_factor / 1_000_000
    write_cost = written * 0.05 * write_multiplier * input_factor / 1_000_000
    output_cost = output * 0.25 * output_factor / 1_000_000
    return {"input_tokens": incoming, "ordinary_input_tokens": ordinary, "cached_input_tokens": cached,
            "cache_write_tokens": written, "output_tokens": output, "reasoning_output_tokens_included": reasoning,
            "nonreasoning_output_tokens": output - reasoning, "long_context_pricing": long,
            "ordinary_input_usd": ordinary_cost, "cached_input_usd": cached_cost,
            "cache_write_input_usd": write_cost, "input_cost_usd": ordinary_cost + cached_cost + write_cost,
            "output_cost_usd": output_cost,
            "total_cost_usd": ordinary_cost + cached_cost + write_cost + output_cost}
