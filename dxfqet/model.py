"""Normalized 2D geometry. All coordinates are DXF world coordinates until export."""
from dataclasses import dataclass, field
from typing import Optional

@dataclass
class Shape:
    kind: str  # polyline, text
    points: list[tuple[float, float]] = field(default_factory=list)
    closed: bool = False
    text: str = ""
    size: float = 3.0
    rotation: float = 0.0
    source_text_type: str = ""
    halign: int = 0
    valign: int = 0
    font_family: str = "Arial"
    layer: str = "0"
    depth: int = 0
    filled: bool = False
    hatch_outline: bool = False
    attribute_tag: str = ""

@dataclass
class Drawing:
    shapes: list[Shape] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    source_entities: int = 0
    resolved_entities: int = 0

    def bounds(self) -> Optional[tuple[float, float, float, float]]:
        pts = [p for s in self.shapes for p in s.points]
        if not pts:
            return None
        return (min(p[0] for p in pts), min(p[1] for p in pts),
                max(p[0] for p in pts), max(p[1] for p in pts))
