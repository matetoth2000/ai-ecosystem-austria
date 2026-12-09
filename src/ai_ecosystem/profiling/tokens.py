"""Local token estimates for evidence allocation."""
from __future__ import annotations

from functools import lru_cache

import tiktoken



@lru_cache(maxsize=2)
def _encoding(name: str):
    return tiktoken.get_encoding(name)


def local_tokens(text: str, config: dict) -> int:
    """Count allocation tokens; this encoding is not asserted to be Luna's."""
    name = config["token_counting"]["allocation_encoding"]
    return len(_encoding(name).encode(text))
