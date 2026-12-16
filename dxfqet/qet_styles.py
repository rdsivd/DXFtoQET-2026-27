"""QET line styles per nesting level (0=MODELSPACE, 1=INSERT, 2=nested INSERT)."""
from dataclasses import dataclass, field

COLORS = ('black', 'blue', 'green', 'red', 'yellow', 'cyan', 'magenta',
          'gray', 'white', 'orange', 'purple', 'brown')
WEIGHTS = ('thin', 'normal', 'ultra', 'big', 'none')
DEFAULT_COLORS = ('black', 'blue', 'green', 'red', 'magenta', 'cyan', 'orange', 'purple')

@dataclass
class QETStyles:
    colors: list[str] = field(default_factory=lambda: list(DEFAULT_COLORS))
    weights: list[str] = field(default_factory=lambda: ['thin'] * len(DEFAULT_COLORS))

    def style(self, depth):
        index = min(max(0, int(depth)), len(self.colors) - 1)
        color = self.colors[index]
        weight = self.weights[index]
        if color not in COLORS or weight not in WEIGHTS:
            raise ValueError(f'Invalid QET style at nesting level {index}')
        return f'line-style:normal;line-weight:{weight};filling:none;color:{color}'
