"""Métricas de progresso tiradas da RAM (só para logs; o agente não vê)."""

from __future__ import annotations

MILESTONES = [
    ("desceu_a_escada", "Desceu para o 1º andar da casa"),
    ("saiu_de_casa", "Chegou em Pallet Town"),
    ("pegou_inicial", "Pegou o primeiro Pokémon"),
    ("route_1", "Chegou na Route 1"),
    ("viridian", "Chegou em Viridian City"),
    ("viridian_forest", "Entrou na Viridian Forest"),
    ("pewter", "Chegou em Pewter City"),
    ("venceu_brock", "Ganhou a primeira insígnia (Brock)"),
]
_MAP_MILESTONES = {
    (4, 0): "desceu_a_escada",
    (3, 0): "saiu_de_casa",
    (3, 19): "route_1",
    (3, 1): "viridian",
    (1, 0): "viridian_forest",
    (3, 2): "pewter",
}
_ORDER = {key: i for i, (key, _) in enumerate(MILESTONES)}
_LABEL = dict(MILESTONES)


class MetricsTracker:
    def __init__(self, state: dict | None = None):
        s = state or {}
        self.maps = set(s.get("maps", []))
        self.tiles = set(s.get("tiles", []))
        self.milestones: dict[str, int] = dict(s.get("milestones", {}))
        self.turns_since_new_map = int(s.get("turns_since_new_map", 0))
        self.last_party = int(s.get("last_party", 0))
        self.last_badges = int(s.get("last_badges", 0))
        self.last_map = s.get("last_map")

    def to_dict(self) -> dict:
        return {
            "maps": sorted(self.maps), "tiles": sorted(self.tiles), "milestones": self.milestones,
            "turns_since_new_map": self.turns_since_new_map, "last_party": self.last_party,
            "last_badges": self.last_badges, "last_map": self.last_map,
        }

    def best_milestone(self) -> str:
        if not self.milestones:
            return ""
        return max(self.milestones, key=lambda k: _ORDER.get(k, -1))

    def update(self, turn: int, ram: dict) -> list[dict]:
        """Atualiza com o estado da RAM e devolve os eventos novos deste turno."""
        events: list[dict] = []
        if not ram.get("ready"):
            self.turns_since_new_map += 1
            return events
        key = f"{ram['map_group']}:{ram['map_num']}"
        if key not in self.maps:
            self.maps.add(key)
            self.turns_since_new_map = 0
            events.append({"event": "mapa_novo", "map": ram["map"], "map_id": key})
        else:
            self.turns_since_new_map += 1
        self.tiles.add(f"{key}:{ram['x']}:{ram['y']}")
        if self.last_map is not None and self.last_map != key:
            events.append({"event": "mudou_de_mapa", "de": self.last_map, "para": key, "map": ram["map"]})
        self.last_map = key

        reached = []
        m = _MAP_MILESTONES.get((ram["map_group"], ram["map_num"]))
        if m:
            reached.append(m)
        if ram["party_count"] >= 1:
            reached.append("pegou_inicial")
        if ram["badges"] >= 1:
            reached.append("venceu_brock")
        for key_m in reached:
            if key_m not in self.milestones:
                self.milestones[key_m] = turn
                events.append({"event": "marco", "marco": key_m, "descricao": _LABEL[key_m]})

        if ram["party_count"] != self.last_party:
            events.append({"event": "time_mudou", "de": self.last_party, "para": ram["party_count"],
                           "time": ram.get("party")})
            self.last_party = ram["party_count"]
        if ram["badges"] != self.last_badges:
            events.append({"event": "insignias", "de": self.last_badges, "para": ram["badges"]})
            self.last_badges = ram["badges"]
        party = ram.get("party") or []
        if party and all(p["hp"] == 0 for p in party):
            events.append({"event": "time_desmaiado"})
        return events

    def row(self, turn: int, ts: str, ram: dict, cost_usd: float) -> dict:
        party = ram.get("party") or []
        return {
            "turn": turn, "ts": ts,
            "map": ram.get("map", ""), "x": ram.get("x", ""), "y": ram.get("y", ""),
            "maps_visited": len(self.maps), "tiles_visited": len(self.tiles),
            "party_count": ram.get("party_count", ""), "level_sum": sum(p["level"] for p in party),
            "badges": ram.get("badges", ""), "money": ram.get("money", ""),
            "turns_since_new_map": self.turns_since_new_map, "cost_usd": round(cost_usd, 6),
        }
