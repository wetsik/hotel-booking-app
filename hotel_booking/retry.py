import asyncio
import random

import httpx


RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


async def post_with_retry(
    client,
    url,
    payload,
    idempotency_key,
    deadline_seconds=5.0,
    base_delay=0.1,
    max_delay=2.0,
):
    if not idempotency_key:
        raise ValueError("Idempotency key is required")

    if min(deadline_seconds, base_delay, max_delay) <= 0:
        raise ValueError("Retry limits must be positive")

    loop = asyncio.get_running_loop()
    deadline = loop.time() + deadline_seconds
    delay = min(base_delay, max_delay)

    async with asyncio.timeout_at(deadline):
        while True:
            try:
                response = await client.post(
                    url,
                    json=payload,
                    headers={
                        "Idempotency-Key": idempotency_key
                    },
                )

                if response.status_code not in RETRYABLE_STATUS:
                    return response

            except httpx.TransportError:
                pass

            remaining = deadline - loop.time()

            if remaining <= 0:
                raise TimeoutError("Retry deadline exceeded")

            jitter = random.uniform(0, delay)

            await asyncio.sleep(min(jitter, remaining))

            delay = min(max_delay, delay * 2)
