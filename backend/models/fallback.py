import httpx


class ModelUnavailable(RuntimeError):
    pass


def retry_delay(error: Exception, attempt: int) -> float | None:
    delay = float(2 ** attempt)
    if isinstance(error, httpx.TransportError):
        return delay
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        if status == 429:
            value = error.response.headers.get("retry-after")
            if value:
                try:
                    requested = float(value)
                except ValueError:
                    return None
                return max(delay, requested) if requested <= 5 else None
            return delay
        if 500 <= status <= 599:
            return delay
    return None
