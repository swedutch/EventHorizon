from dataclasses import dataclass, field


@dataclass
class Selection:
    snapshot: list
    start: str
    excluded: set = field(default_factory=set)

    def members(self, end):
        a, b = sorted((self.snapshot.index(self.start), self.snapshot.index(end)))
        return [identity for identity in self.snapshot[a:b + 1] if identity not in self.excluded]

    def changed(self, items):
        return self.snapshot != [i.identity for i in items]
