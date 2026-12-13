from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from ..domain import FullTextError


DOWNLOAD_TIMEOUT_SECONDS = 60


def download(url: str, *, max_bytes: int) -> tuple[bytes, str]:
    try:
        with urlopen(url, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            content = response.read(max_bytes + 1)
            source_url = response.geturl()
    except HTTPError as error:
        if error.code == 404:
            raise FullTextError("full_text_unavailable", 404) from error
        raise FullTextError("provider_http_error", 502) from error
    except TimeoutError as error:
        raise FullTextError("provider_timeout", 504) from error
    except URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise FullTextError("provider_timeout", 504) from error
        raise FullTextError("provider_unavailable", 502) from error
    except (OSError, HTTPException) as error:
        raise FullTextError("provider_unavailable", 502) from error
    if len(content) > max_bytes:
        raise FullTextError("full_text_too_large", 502)
    return content, source_url
