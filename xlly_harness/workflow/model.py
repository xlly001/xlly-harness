from dataclasses import dataclass, field, asdict


@dataclass
class Step:
    id: str
    action: str
    params: dict = field(default_factory=dict)
    depends_on: list = field(default_factory=list)
    on_error: str = "abort"
    retry: int = 0
    timeout: int = 60
    output_key: str = ""

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        return Step(
            id=d["id"],
            action=d["action"],
            params=d.get("params") or {},
            depends_on=d.get("depends_on") or [],
            on_error=d.get("on_error", "abort"),
            retry=d.get("retry", 0),
            timeout=d.get("timeout", 60),
            output_key=d.get("output_key", d["id"]),
        )


@dataclass
class Workflow:
    id: str
    name: str
    trigger: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    enabled: bool = True
    created: str = ""

    def to_dict(self):
        return {
            "id": self.id, "name": self.name,
            "trigger": self.trigger,
            "steps": [s.to_dict() if isinstance(s, Step) else s
                      for s in self.steps],
            "enabled": self.enabled, "created": self.created,
        }

    @staticmethod
    def from_dict(d):
        return Workflow(
            id=d["id"], name=d.get("name", d["id"]),
            trigger=d.get("trigger") or {},
            steps=[Step.from_dict(s) for s in d.get("steps", [])],
            enabled=d.get("enabled", True),
            created=d.get("created", ""),
        )
