"""Classify failures and back off without replaying tool actions."""
import time

from .errors import LLMError, ModelUnavailable


def transient(exc):
    """Inspect wrapped transport errors; never retry authentication/schema failures."""
    import httpx
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in {408, 429, 500, 502, 503, 504}
        if isinstance(exc, (httpx.TransportError, ConnectionError, TimeoutError)):
            return True
        if isinstance(exc, OSError) and getattr(exc, 'winerror', None) in {10053, 10054, 10060}:
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def retry_transport(exc, attempt, max_retries, provider):
    import httpx
    if transient(exc):
        if attempt >= max_retries:
            raise ModelUnavailable(
                f"{provider} connection unavailable after {attempt + 1} attempts: {exc}"
            ) from exc
        time.sleep(min(2 ** attempt, 8))
        return
    # A definite HTTP rejection cannot improve on retry. Preserve the existing
    # bounded retry for adapters that raise an unclassified request exception.
    if isinstance(exc, httpx.HTTPStatusError) or attempt >= max_retries:
        raise LLMError(f"{provider} request failed: {exc}") from exc
