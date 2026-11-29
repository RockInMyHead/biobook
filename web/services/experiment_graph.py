from __future__ import annotations


class ExperimentGraphScopePolicy:
    _VALID = frozenset({"mine", "network", "all"})

    def resolve(self, scope: str, *, is_admin: bool) -> str:
        normalized = (scope or "mine").lower()
        if normalized not in self._VALID:
            normalized = "mine"
        if normalized == "all" and not is_admin:
            normalized = "mine"
        return normalized