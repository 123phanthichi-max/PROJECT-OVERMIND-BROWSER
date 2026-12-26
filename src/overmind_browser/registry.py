"""Fresh page/frame registry. Resolve live handles at action time, not from stale snapshots."""

from __future__ import annotations
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True, slots=True)
class FrameDescriptor:
    page_key: int
    name: str
    url: str
    attached: bool

class BrowserRegistry:
    def __init__(self) -> None:
        self._pages: dict[int, Any] = {}
        self._active_page_key: int | None = None

    def register_page(self, page: Any) -> int:
        key = id(page)
        self._pages[key] = page
        self._active_page_key = key
        page.on("close", lambda *_: self.unregister_page(key))
        page.on("popup", self.register_page)
        return key

    def unregister_page(self, key: int) -> None:
        self._pages.pop(key, None)
        if self._active_page_key == key:
            self._active_page_key = next(reversed(self._pages), None) if self._pages else None

    def set_active(self, page: Any) -> None:
        key = id(page)
        if key not in self._pages:
            raise KeyError("Page is not registered or has already closed.")
        self._active_page_key = key

    def active_page(self) -> Any:
        page = self._pages.get(self._active_page_key) if self._active_page_key is not None else None
        if page is None or page.is_closed():
            raise RuntimeError("No live active browser page.")
        return page

    def pages(self) -> tuple[Any, ...]:
        live = []
        for key, page in list(self._pages.items()):
            if page.is_closed():
                self.unregister_page(key)
            else:
                live.append(page)
        return tuple(live)

    def resolve_frame(self, page: Any, *, name: str | None = None, url_contains: str | None = None) -> Any:
        """Search the current frame list every time; detached handles are never cached."""
        for frame in page.frames:
            try:
                if frame.is_detached():
                    continue
                if name is not None and frame.name != name:
                    continue
                if url_contains is not None and url_contains not in frame.url:
                    continue
                return frame
            except Exception:
                continue
        raise LookupError("No currently attached frame matched the requested identity.")

    def frame_descriptors(self, page: Any) -> tuple[FrameDescriptor, ...]:
        rows = []
        for frame in page.frames:
            try:
                rows.append(FrameDescriptor(
                    page_key=id(page), name=frame.name, url=frame.url,
                    attached=not frame.is_detached(),
                ))
            except Exception:
                continue
        return tuple(rows)
