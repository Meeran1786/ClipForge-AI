"""Video sources. Add a platform by writing an IngestSource and listing it here."""

from __future__ import annotations

from .base import IngestError, IngestRefused, IngestSource, SourceMeta
from .ytdlp_source import KickSource, TwitchSource, YouTubeSource

SOURCES: list[IngestSource] = [YouTubeSource(), TwitchSource(), KickSource()]

PLATFORM_LABELS = {s.kind: s.label for s in SOURCES} | {"local": "Local file"}


def source_for(url: str) -> IngestSource | None:
    return next((s for s in SOURCES if s.matches(url)), None)


def source_by_kind(kind: str) -> IngestSource | None:
    return next((s for s in SOURCES if s.kind == kind), None)


def detect_platform(url: str) -> str | None:
    source = source_for(url)
    return source.kind if source else None


def link_fingerprint(url: str) -> str | None:
    """The same video, however its link is written: the platform's video id where the link shows one,
    otherwise the link without its query noise. Works offline."""
    import re
    from urllib.parse import parse_qs, urlparse

    kind = detect_platform(url)
    if kind is None:
        return None
    parsed = urlparse(url.strip())
    path = parsed.path.rstrip("/")
    if kind == "youtube":
        vid = (parse_qs(parsed.query).get("v") or [None])[0]
        if not vid and (parsed.hostname or "").lower().endswith("youtu.be"):
            vid = path.lstrip("/").split("/")[0]
        if not vid:
            m = re.search(r"/(?:shorts|live|embed)/([\w-]{6,})", path)
            vid = m.group(1) if m else None
        if vid:
            return f"youtube:{vid}"
    if kind == "twitch":
        m = re.search(r"/videos/(\d+)", path)
        if m:
            return f"twitch:{m.group(1)}"
    return f"{kind}:{(parsed.hostname or '').lower().removeprefix('www.')}{path.lower()}"


__all__ = [
    "SOURCES",
    "PLATFORM_LABELS",
    "IngestError",
    "IngestRefused",
    "IngestSource",
    "SourceMeta",
    "detect_platform",
    "link_fingerprint",
    "source_by_kind",
    "source_for",
]
