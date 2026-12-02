"""The simplified city of the prototype (brief, slide 25: "the city map should be simplified").

The same data drives the frontend map (src/model.ts); tests/test_parity.py checks that both copies
are identical, so edge and node indices sent over the API mean the same thing on both sides.

Convention: the first Z nodes are the scooter zones, the remaining nodes are road junctions.
"""
from __future__ import annotations

from dataclasses import dataclass, field

CAP = 10            # van capacity (brief, slide 22)
SEED = 42           # seed of the original annealing (kept so results match the frontend)
STEPS = 240         # iterations of the original annealing


@dataclass(frozen=True)
class Node:
    name: str
    x: float
    y: float


@dataclass(frozen=True)
class Road:
    a: int
    b: int
    km: float
    min: float          # free-flow minutes
    main: bool          # main roads suffer more from traffic
    name: str
    oneway: bool = False  # directed graph: a one-way road can only be driven a -> b


@dataclass(frozen=True)
class Level:
    name: str
    total: int          # scooters in the fleet (150-200)
    scale: int          # imbalance multiplier
    window: int         # minutes until the next time slot starts
    vans: int           # default number of vans (2-5)


@dataclass(frozen=True)
class Period:
    name: str
    end: int            # minute of the day when the next slot starts
    traffic: float      # traffic intensity: main roads x(1+traffic), other roads x(1+traffic/4)
    d: tuple            # stock - target per zone (positive = pick up)


NODES = (
    Node("Tech Park", 80, 80), Node("Dormitories", 620, 80),
    Node("Park", 80, 252), Node("South Quarter", 620, 252),
    Node("Station", 202, 168), Node("Market", 504, 168),
    Node("West Gate", 261, 80), Node("East Gate", 431, 80),
    Node("West Ramp", 261, 252), Node("East Ramp", 431, 252),
)

ROADS = (
    Road(6, 7, 1, 4, True, "Moon Bridge"), Road(0, 6, 1, 4, True, "Engineers Street"),
    Road(7, 1, 1, 4, True, "University Street"), Road(2, 8, .6, 3, False, "Park Alley"),
    Road(8, 9, .7, 3, True, "South Bridge"), Road(9, 3, .7, 3, False, "South Street"),
    Road(6, 4, .45, 2, False, "Station Lane"),
    Road(4, 8, .5, 2, False, "West Embankment"),
    Road(7, 5, .6, 3, False, "Trade Ramp"), Road(5, 9, .5, 3, False, "East Embankment"),
    Road(0, 2, 1.4, 7, False, "Science Boulevard"), Road(1, 3, 1.5, 7, False, "Residential Street"),
    Road(5, 1, .85, 3, False, "Market Street"), Road(0, 4, .8, 3, False, "Station Road"),
)

LEVELS = (
    Level("01 · Closed Bridge", 150, 1, 20, 2),
    Level("02 · City Hour", 180, 2, 45, 3),
    Level("03 · Full Fleet", 200, 3, 55, 5),
)

PERIODS = (
    Period("Night → Morning", 420, 0, (8, -8, 6, -6, 0, 0)),
    Period("Morning → Day", 600, .7, (-7, 7, -3, 6, 1, -4)),
    Period("Day → Evening", 1020, .35, (6, 3, -2, 3, -8, -2)),
    Period("Evening → Night", 1320, .85, (-4, 5, 3, 4, -4, -4)),
)

HOMES = (0, 2, 4, 1, 5)                      # where van i stands (it stays on the map, no rural areas)
BASE_STOCK = (35, 22, 27, 23, 19, 24)        # 150 scooters; extra scooters are spread evenly

# Zone types follow the brief (slide 21); they drive the demand simulation.
ZONE_TYPES = ("business", "residential", "leisure", "residential", "transport", "shopping")


@dataclass
class City:
    """A road graph + zones + vans.  Built-in city or a benchmark instance."""
    nodes: tuple = NODES
    roads: tuple = ROADS
    zones: int = 6
    homes: tuple = HOMES
    traffic: tuple = tuple(p.traffic for p in PERIODS)
    period_names: tuple = tuple(p.name for p in PERIODS)
    cap: int = CAP
    zone_types: tuple = ZONE_TYPES
    extra: dict = field(default_factory=dict)


CITY = City()


def initial_stock(total: int) -> list[int]:
    """Same rule as the frontend: 150 base scooters, the rest spread evenly over the zones."""
    extra = total - 150
    return [n + extra // 6 + (1 if i < extra % 6 else 0) for i, n in enumerate(BASE_STOCK)]
