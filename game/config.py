WIDTH = 1280
HEIGHT = 800
FPS = 60
SIM_TICK = 1.0 / 15.0
SIM_MAX_BACKLOG = 6.0
SIM_LOOKAHEAD = 1.0
SIM_DT_SMOOTHING = 0.05
SIM_COST_SMOOTHING = 0.05
SIM_MAX_SLICE = 0.05
SIM_CATCHUP_GAIN = 0.5

CAMERA_ZOOM_MIN = 0.05
CAMERA_ZOOM_MAX = 8.0
CAMERA_START_ZOOM = 2.5
CAMERA_ZOOM_SENSITIVITY = 0.15
CAMERA_PAN_SENSITIVITY = 0.5

SIM_SPEEDS = [1.0, 2.0, 4.0, 8.0, 16.0]
DEFAULT_SPEED_INDEX = SIM_SPEEDS.index(1.0)

DEFAULT_SEND_PERCENT = 50
SEND_PERCENT_STEP = 10
MIN_SEND_PERCENT = 10
MAX_SEND_PERCENT = 100

DEFAULT_DIFFICULTY_INDEX = 1

BOTTOM_BAR_MIN_HEIGHT = 96
BAR_DRAG_TOLERANCE = 25

TOP_BAR_HEIGHT = 72
BOTTOM_BAR_HEIGHT = 130

POPUP_WIDTH_RATIO = 0.62
POPUP_HEIGHT_RATIO = 0.70

HELP_CONTENT_WIDTH = 1200

FONT_PATH = None

BACKGROUND = (7, 10, 20)
PANEL = (15, 20, 34)
PANEL_LIGHT = (23, 30, 48)

TEXT = (230, 235, 245)
MUTED_TEXT = (145, 155, 175)

LANE_COLOR = (42, 50, 70)
LANE_HIGHLIGHT = (125, 150, 190)

NEUTRAL_COLOR = (115, 120, 130)
STAR_CORE_COLOR = (245, 248, 255)

SELECTION_COLOR = (255, 240, 120)
VALID_TARGET_COLOR = (120, 230, 160)

PLAYER_ID = 0
DEFAULT_PLAYER_EMPIRE_INDEX = 0
PLAYER_EMPIRE_INDEX = 0

STAR_COUNT = 500
EMPIRE_COUNT = 4

GALAXY_CENTER_X = WIDTH // 2
GALAXY_CENTER_Y = (
    TOP_BAR_HEIGHT
    + (
        HEIGHT
        - TOP_BAR_HEIGHT
        - BOTTOM_BAR_HEIGHT
    )
    // 2
)

GALAXY_ARM_COUNT = 4
GALAXY_ARM_PITCH = 2.5
GALAXY_ARM_WIND = 0.35
GALAXY_CORE_RATIO = 0.05
GALAXY_CORE_RADIUS = 175.0
GALAXY_BRANCH_RATIO = 0.04
EMPIRE_CORE_PLACEMENT_RADIUS = 420.0
EMPIRE_CORE_MIN_SPACING = 200.0

MIN_STAR_DISTANCE = 65

EDGE_MIN_LENGTH = 45
EDGE_MAX_LENGTH = 75

LANE_BRIDGE_MAX = 150.0

ARM_OUTWARD_STEP_MIN = 55.0
ARM_OUTWARD_STEP_MAX = 75.0

STAR_RADIUS = 5
OWNED_STAR_RADIUS = 6

ARM_MAX_RADIUS = 1100
GALAXY_ARM_SCALE_SYSTEMS = 600

BRANCH_CHANCE = 0.20
BRANCH_ANGLE_MIN = 0.25
BRANCH_ANGLE_MAX = 0.35

STARTING_SHIPS = 35.0

NEUTRAL_SHIPS_MIN = 0
NEUTRAL_SHIPS_MAX = 0

PRODUCTION_MIN = 0.05
PRODUCTION_MAX = 0.25

PRODUCTION_A = -2.5
PRODUCTION_B = 1.75
PRODUCTION_C = 0.75

COLONIZATION_DELAY_BASE = 10.0
COLONIZATION_DELAY_PER_CAPTURE = 4.0
COLONIZATION_DELAY_PER_SYSTEM = 0.01
COLONIZATION_RATE_WINDOW = 60.0
COLONIZATION_RAMP_TIME = 30.0

FLEET_SPEED = 10.0

COMMAND_DISRUPTION_DURATION = 180.0
COMMAND_SHIP_HULL = 30.0
COMMAND_SHIP_SPEED_MULT = 1.0
COMMAND_SHIP_DAMAGE_PER_SHIP = 0.12
COMMAND_SHIP_REPAIR_RATE = 2.0
COMMAND_SHIP_SCAN_RADIUS = 700.0
COMMAND_SHIP_COLOR = (255, 225, 125)
COMMAND_SHOW_ENEMY_CAPITALS = False
COMMAND_DARK_EMPIRE_MARKER_COLOR = (195, 205, 225)
COMMAND_AI_DEPTH_WEIGHT = 50.0
COMMAND_AI_GARRISON_WEIGHT = 0.07
COMMAND_AI_DANGER_WEIGHT = 0.25
COMMAND_AI_ESCAPE_THRESHOLD = 0.5
COMMAND_AI_RELOCATE_COOLDOWN = 18.0

ESCORT_RECRUIT_STEP = 25
ESCORT_DPS_PER_SHIP = 0.12
ESCORT_HIT_BASE = 10.0
ESCORT_LOSS_FACTOR = 0.5

GATHERING_POINT_COLOR = (255, 160, 40)
SHIP_DISPATCH_THRESHOLD = 1.0
GATHER_HOP_WEIGHT = 2.0
GATHER_SHIP_WEIGHT = 1.0

COMBAT_TICKS_PER_SECOND = 15.0
GATHERING_DISPATCH_INTERVAL = 1.0
FLEET_MERGE_THRESHOLD = 80
NUCLEAR_ENABLED = True
NUCLEAR_KILLS_FLEETS = True

COMBAT_MIN_SHIPS = 0.5
COMBAT_RANGE = 80.0
HIT_K = 10.0
COMBAT_JITTER_MIN = 0.55
COMBAT_JITTER_MAX = 1.45

DEFENDER_BONUS = 1.1
ATTACKER_DAMAGE_PER_SHIP = 0.5
DEFENDER_DAMAGE_PER_SHIP = 0.75
ATTACKER_SHOTS_PER_SECOND = 8.0
DEFENDER_SHOTS_PER_SECOND = 12.0

SYSTEM_VS_SYSTEM_PER_SHIP = 0.06
FLEET_VS_FLEET_PER_SHIP = 0.12

SHOT_LIFETIME = 0.38
MAX_VISIBLE_SHOTS = 500
SHOT_IMPACT_DURATION = 0.24
MAX_VISIBLE_IMPACTS = 240

GUN_RANGE_BASE = 50.0
GUN_RANGE_EXPONENT = 0.1505
FLEET_GUN_RANGE_MULT = 0.5

GUN_RANGE_FILL_ALPHA = 18
GUN_RANGE_RING_ALPHA = 70

AI_THINK_INTERVAL = 1.0
AI_STRATEGIC_LEVEL = 0
AI_FALLIBILITY = 0.0
FALLIBLE_MISJUDGE_PERIOD = 45.0
FALLIBLE_MISJUDGE_CHANCE = 0.9
FALLIBLE_MISJUDGE_DEPTH = 0.7
FALLIBLE_OVERLOOK_PERIOD = 45.0
FALLIBLE_OVERLOOK_CHANCE = 0.4
FALLIBLE_THIN_GARRISON = 15.0
FALLIBLE_CONQUEST_REST = 30.0
FALLIBLE_THREAT_PERIOD = 30.0
FALLIBLE_THREAT_IGNORE_CHANCE = 0.3
FALLIBLE_RECKLESS_CHANCE = 0.5
FALLIBLE_RECKLESS_COMMIT = 0.95
FALLIBLE_IMPULSE_CHANCE = 0.25
FALLIBLE_SCATTER_CHANCE = 0.5
FALLIBLE_PARTIAL_MIN = 0.3
AI_ATTACK_THRESHOLD = 20.0
AI_RESERVE_SHIPS = 1.0
AI_REAR_GUARD_MAX = 10
AI_FRONT_LINE_RESERVE = 15
AI_MIN_ATTACK_RATIO = 1.35
AI_BOLDNESS_FACTOR = 0.1
AI_COOLDOWN = 10.0
AI_MAX_EXPANSIONS_PER_TICK = 3
AI_NEUTRAL_PRIORITY_BONUS = 2.0
AI_BLITZ_POWER_RATIO = 1.8
AI_BLITZ_WAVE_SIZE = 3
AI_BLITZ_LOCAL_RATIO = 1.2
AI_BLITZ_COOLDOWN = 4.0
AI_DEFENSE_STRONGPOINTS = 4
AI_REAR_RELEASE_MULTIPLIER = 1.5
AI_REAR_SEND_PERCENT = 60
AI_MAX_REAR_DISPATCHES = 3
AI_BREAKTHROUGH_CONCENTRATION = 0.25
AI_BREAKTHROUGH_MIN_SURPLUS = 100
AI_BREAKTHROUGH_FOCUS_DURATION = 15.0
AI_BREAKTHROUGH_EXTRA_AGGRESSIVE = 2.0

AI_MASSING_CHANCE = 0.03
AI_MASSING_MIN_SURPLUS = 80
AI_MASSING_TARGET_RATIO = 2.5
AI_MASSING_FOCUS_DURATION = 20.0
AI_MASSING_STAGE_RETENTION = 25
AI_MASSING_LAUNCH_PERCENT = 75

NUCLEAR_DOMINANCE_RATIO = 5.0
NUCLEAR_DOMINANCE_ABS_GAP = 20000.0
NUCLEAR_MISSILES_PER_EMPIRE = 3
NUCLEAR_MIN_RUNAWAY_START_MULT = 10.0
NUCLEAR_LAUNCH_CHANCE = 0.01
NUCLEAR_DELIBERATION_TIME = 30.0
NUCLEAR_LAUNCH_LOCKOUT = 300.0
NUCLEAR_NUKED_GRACE = 120.0
NUCLEAR_MISSILE_SPEED_MULT = 5.0
NUCLEAR_KILL_FRACTION = 1.0
NUCLEAR_SPLASH_FRACTION = 1.0
NUCLEAR_EFFECT_RADIUS = 250.0
NUCLEAR_GLOBAL_COOLDOWN = 60.0
NUCLEAR_SPITE_SYSTEM_THRESHOLD = 3
NUCLEAR_PRODUCTION_DAMAGE = 0.9
NUCLEAR_PRODUCTION_TARGET_WEIGHT = 150.0
NUCLEAR_ESCORT_TARGET_WEIGHT = 1.0
NUCLEAR_MIN_BENEFIT_RATIO = 1.25
NUCLEAR_SELF_DAMAGE_WEIGHT = 1.0
NUCLEAR_COMMAND_TARGET_VALUE = 500.0
PATH_CACHE_LIMIT = 20000
COMBAT_STATIC_CACHE_RADIUS = 250.0
COMBAT_STATIC_CACHE_MAX_NEIGHBORS = 256
NUCLEAR_DEPOT_CHANCE = 0.03
NUCLEAR_DEPOT_MIN = 1
NUCLEAR_DEPOT_MAX = 5

HAPPINESS_MAX = 100.0
DEFAULT_HAPPINESS = 50.0
HAPPINESS_PEACETIME_RECOVERY = 0.3
CASUALTY_WINDOW = 120.0
CASUALTY_UNREST_FACTOR = 0.5
EXPANSION_INSTABILITY = 0.01
NUKE_LAUNCHER_HAPPINESS_COST = 15.0
UNREST_TOLERANCE_FLOOR = 0.5
HAPPINESS_REBELLION_THRESHOLD = 40.0

REBELLION_CHECK_INTERVAL = 10.0
REBELLION_BASE_CHANCE = 0.1
REBELLION_SHIP_SCALE = 20.0
REBIRTH_CHANCE = 0.25
REBIRTH_REGION_SIZE = 10
BETRAYAL_WEIGHT = 0.4
REVOLT_SECTOR_RADIUS = 350.0
REVOLT_SPREAD_CHANCE = 0.5
MAX_REBEL_EMPIRES = 15 # prevent an overload of empires
REBEL_HAPPINESS = 100.0 # prevent rebellions from instanly being rebelled against
REBEL_COLOR_MIN_DISTANCE = 150.0
REBEL_EMPIRE_SUFFIXES = [
    "Free State",
    "Revolutionary Council",
    "Independence League",
    "Liberation Front",
    "Sovereign Worlds",
    "Collective",
    "Commonwealth",
    "Republic",
    "Free State",
    "Accord",
    "Council",
    "Congress",
    "Comittee",
    "Corporation",
    "Cartel",
    "Fleet",
]
REBEL_COLORS = [
    (205, 205, 220),
    (175, 120, 200),
    (200, 150, 90),
    (90, 185, 200),
    (215, 110, 135),
    (140, 200, 120),
]

EXPLOSION_DURATION = 3.6
SHAKE_DURATION = 1.35
SHAKE_INTENSITY = 19


DIPLOMACY_DEFAULT_RELATION = -20.0
DIPLOMACY_AGGRESSION_FLOOR = -10.0
DIPLOMACY_REBEL_PARENT_RELATION = -100.0
DIPLOMACY_MILITARY_WEIGHT = 1.0
DIPLOMACY_TERRITORY_WEIGHT = 0.8
DIPLOMACY_AI_STALEMATE_DELAY = 60.0

ALLIANCE_THRESHOLD = 90.0
ALLIANCE_RELATION = 98.0
ALLIANCE_END_RELATION = 35.0
ALLIANCE_FORM_RATIO = 1.25
ALLIANCE_FORM_COMBINED_RATIO = 0.60
ALLIANCE_END_RATIO = 1.05
ALLIANCE_END_COMBINED_RATIO = 0.48
ALLIANCE_MILITARY_WEIGHT = 0.65
ALLIANCE_TERRITORY_WEIGHT = 0.35
ALLIANCE_MIN_RELATION = -75.0
ALLIANCE_REQUEST_SCORE = 0.40
ALLIANCE_ACCEPT_SCORE = 0.38
ALLIANCE_CHECK_INTERVAL = 2.0
ALLIANCE_ACCESS_GRACE = 30.0
ALLIANCE_RETRY_DELAY = 120.0
ALLIANCE_TARGET_BONUS = 40.0
ALLIANCE_SCORE_PRESSURE = 0.45
ALLIANCE_SCORE_TRUST = 0.20
ALLIANCE_SCORE_OPPOSITION = 0.15
ALLIANCE_SCORE_PERSONALITY = 0.20


WORMHOLE_DIFFICULTY = "Normal"
WORMHOLE_PRESETS = {
    "Hard": {"interval": (180.0, 360.0), "formation": (15.0, 20.0), "lifetime": (25.0, 50.0), "maximum": 1},
    "Brutal": {"interval": (75.0, 170.0), "formation": (5.0, 15.0), "lifetime": (50.0, 500.0), "maximum": 2},
}
WORMHOLE_MIN_DISTANCE = 300.0
WORMHOLE_PAIR_ATTEMPTS = 48
WORMHOLE_TRAVEL_DISTANCE = 80.0
WORMHOLE_TRAVEL_SPEED = 20.0
WORMHOLE_CLOSING_WARNING = 10.0
WORMHOLE_AI_COMMITMENT = 0.72
WORMHOLE_AI_ISOLATION_RATIO = 0.65
WORMHOLE_AI_NEIGHBOR_THREAT = 0.35
WORMHOLE_AI_RETURN_MARGIN = 10.0
WORMHOLE_AI_THREAT_FRACTION = 0.65
WORMHOLE_AI_PRODUCTION_BONUS = 16.0
WORMHOLE_AI_MAX_ATTACKS = 1
WORMHOLE_ROUTE_RETRY = 2.0
WORMHOLE_FORMING_COLOR = (168, 125, 255)
WORMHOLE_ACTIVE_COLOR = (82, 231, 244)
WORMHOLE_CLOSING_COLOR = (255, 169, 85)


PERSONALITY_ATTRIBUTES = (
    "aggression", "expansionism", "opportunism", "defensiveness",
    "risk_tolerance", "diplomatic_tendency", "nuclear_aggression",
    "military_concentration", "strategic_patience",
)

PERSONALITY_GENERATED_RANGE = (20, 80)
PERSONALITY_REBEL_VARIATION = 18
PERSONALITY_REBEL_BIAS = {"aggression": 8, "opportunism": 8, "strategic_patience": -5}
PERSONALITY_WEIGHTS = {
    "attack_threshold": {"aggression": -0.18, "expansionism": -0.12, "strategic_patience": 0.18},
    "attack_ratio": {"risk_tolerance": -0.20, "aggression": -0.06, "strategic_patience": 0.12},
    "reserve": {"defensiveness": 0.45, "strategic_patience": 0.20, "aggression": -0.12},
    "commitment": {"aggression": 0.07, "risk_tolerance": 0.06, "defensiveness": -0.14, "strategic_patience": -0.06},
    "expansion_budget": {"expansionism": 0.55, "strategic_patience": -0.20},
    "cooldown": {"aggression": -0.20, "expansionism": -0.20, "strategic_patience": 0.30},
    "neutral_priority": {"expansionism": 0.65, "diplomatic_tendency": 0.35, "aggression": -0.30},
    "defense": {"defensiveness": 0.45, "strategic_patience": 0.15},
    "concentration": {"military_concentration": 0.65, "strategic_patience": 0.20},
    "massing_surplus": {"strategic_patience": 0.35, "military_concentration": -0.15},
    "massing_readiness": {"strategic_patience": 0.30, "risk_tolerance": -0.15},
    "nuclear_chance": {"nuclear_aggression": 0.85},
    "nuclear_deliberation": {"nuclear_aggression": -0.45, "strategic_patience": 0.20},
    "war_delay": {"aggression": -0.30, "diplomatic_tendency": 0.50, "strategic_patience": 0.20},
    "command_protection": {"defensiveness": 0.40, "risk_tolerance": -0.15, "strategic_patience": 0.15},
}

PERSONALITY_MIN_ATTACK_RATIO = 1.05
PERSONALITY_MIN_COMMITMENT = 0.50
PERSONALITY_MAX_COMMITMENT = 0.95
PERSONALITY_UNREST_RESERVE = 12.0
PERSONALITY_UNREST_CAUTION = 0.35
PERSONALITY_OPPORTUNITY_BONUS = 24.0
PERSONALITY_NEUTRAL_BONUS = 12.0
PERSONALITY_WAR_OPPORTUNITY_RATIO = 1.65
PERSONALITY_WAR_RELATION_COST = 0.8
PERSONALITY_NUCLEAR_STAGING_PENALTY = 0.55

PERSONALITY_DEFECTION_MEMORY = 120.0
PERSONALITY_DEFECTION_PRIORITY = 20.0
PERSONALITY_BORDER_RESERVE_FRACTION = 0.25
PERSONALITY_HOSTILE_RESERVE_FRACTION = 0.12
PERSONALITY_MAX_BORDER_RESERVE_FRACTION = 0.45
PERSONALITY_OPPORTUNISTIC_WAR_AGGRESSION = 65
PERSONALITY_OPPORTUNISTIC_WAR_DIPLOMACY = 65
PERSONALITY_OPPORTUNISTIC_WAR_UNREST = 0.4
PERSONALITY_DEFENSE_FIRST_THRESHOLD = 65
PERSONALITY_COMMAND_NUCLEAR_PENALTY = 1000.0
PERSONALITY_MASSING_CHANCE_SCALE = 0.35
PERSONALITY_FRONT_REINFORCE_BONUS = 120.0
PERSONALITY_LAST_STAND_POWER_RATIO = 2.0
PERSONALITY_INBOUND_ENEMY_WEIGHT = 0.5

ACHIEVEMENT_LOW_SHIPS = 10
ACHIEVEMENT_HUBRIS_SHARE = 0.90
ACHIEVEMENT_HUBRIS_LOSS = 0.90
ACHIEVEMENT_ENEMY_SHARE = 0.95

DIFFICULTY_PRESETS = {
    "Easy": {
        "WORMHOLE_DIFFICULTY": "Easy",
        "AI_STRATEGIC_LEVEL": 0,
        "AI_FALLIBILITY": 1.0,
        "NUCLEAR_ENABLED": False,
        "CASUALTY_UNREST_FACTOR": 0.2,
        "HAPPINESS_PEACETIME_RECOVERY": 0.6,
        "HAPPINESS_REBELLION_THRESHOLD": 30.0,
        "REBELLION_BASE_CHANCE": 0.04,
        "BETRAYAL_WEIGHT": 0.15,
        "REVOLT_SPREAD_CHANCE": 0.3,
        "AI_THINK_INTERVAL": 2.0,
        "AI_BOLDNESS_FACTOR": 0.05,
        "AI_MIN_ATTACK_RATIO": 1.8,
        "AI_BLITZ_POWER_RATIO": 2.4,
        "AI_COOLDOWN": 15.0,
        "AI_MAX_EXPANSIONS_PER_TICK": 1,
        "AI_REAR_GUARD_MAX": 15,
        "AI_FRONT_LINE_RESERVE": 20,
        "AI_BREAKTHROUGH_CONCENTRATION": 0.15,
        "AI_MASSING_CHANCE": 0.01,
        "AI_MASSING_MIN_SURPLUS": 150,
        "AI_MASSING_TARGET_RATIO": 3.5,
        "NUCLEAR_LAUNCH_CHANCE": 0.01,
        "NUCLEAR_DOMINANCE_RATIO": 10.0,
    },
    "Normal": {
        "WORMHOLE_DIFFICULTY": "Normal",
        "AI_STRATEGIC_LEVEL": 0,
        "AI_FALLIBILITY": 0.0,
        "NUCLEAR_ENABLED": True,
        "CASUALTY_UNREST_FACTOR": 0.5,
        "HAPPINESS_PEACETIME_RECOVERY": 0.3,
        "HAPPINESS_REBELLION_THRESHOLD": 40.0,
        "REBELLION_BASE_CHANCE": 0.1,
        "BETRAYAL_WEIGHT": 0.4,
        "REVOLT_SPREAD_CHANCE": 0.5,
        "AI_THINK_INTERVAL": 1.0,
        "AI_BOLDNESS_FACTOR": 0.1,
        "AI_MIN_ATTACK_RATIO": 1.35,
        "AI_BLITZ_POWER_RATIO": 1.8,
        "AI_COOLDOWN": 10.0,
        "AI_MAX_EXPANSIONS_PER_TICK": 2,
        "AI_REAR_GUARD_MAX": 10,
        "AI_FRONT_LINE_RESERVE": 15,
        "AI_BREAKTHROUGH_CONCENTRATION": 0.25,
        "AI_MASSING_CHANCE": 0.03,
        "AI_MASSING_MIN_SURPLUS": 80,
        "AI_MASSING_TARGET_RATIO": 2.5,
        "NUCLEAR_LAUNCH_CHANCE": 0.02,
        "NUCLEAR_DOMINANCE_RATIO": 5.0,
    },
    "Hard": {
        "WORMHOLE_DIFFICULTY": "Hard",
        "AI_STRATEGIC_LEVEL": 1,
        "AI_FALLIBILITY": 0.0,
        "NUCLEAR_ENABLED": True,
        "CASUALTY_UNREST_FACTOR": 0.5,
        "HAPPINESS_PEACETIME_RECOVERY": 0.3,
        "HAPPINESS_REBELLION_THRESHOLD": 40.0,
        "REBELLION_BASE_CHANCE": 0.1,
        "BETRAYAL_WEIGHT": 0.4,
        "REVOLT_SPREAD_CHANCE": 0.5,
        "AI_THINK_INTERVAL": 0.75,
        "AI_BOLDNESS_FACTOR": 0.18,
        "AI_MIN_ATTACK_RATIO": 1.2,
        "AI_BLITZ_POWER_RATIO": 1.55,
        "AI_COOLDOWN": 7.0,
        "AI_MAX_EXPANSIONS_PER_TICK": 3,
        "AI_REAR_GUARD_MAX": 8,
        "AI_FRONT_LINE_RESERVE": 12,
        "AI_BREAKTHROUGH_CONCENTRATION": 0.35,
        "AI_MASSING_CHANCE": 0.05,
        "AI_MASSING_MIN_SURPLUS": 60,
        "AI_MASSING_TARGET_RATIO": 2.0,
        "NUCLEAR_LAUNCH_CHANCE": 0.05,
        "NUCLEAR_DOMINANCE_RATIO": 3,
    },
    "Brutal": {
        "WORMHOLE_DIFFICULTY": "Brutal",
        "AI_STRATEGIC_LEVEL": 2,
        "AI_FALLIBILITY": 0.0,
        "NUCLEAR_ENABLED": True,
        "CASUALTY_UNREST_FACTOR": 0.5,
        "HAPPINESS_PEACETIME_RECOVERY": 0.3,
        "HAPPINESS_REBELLION_THRESHOLD": 40.0,
        "REBELLION_BASE_CHANCE": 0.1,
        "BETRAYAL_WEIGHT": 0.4,
        "REVOLT_SPREAD_CHANCE": 0.5,
        "AI_THINK_INTERVAL": 0.5,
        "AI_BOLDNESS_FACTOR": 0.3,
        "AI_MIN_ATTACK_RATIO": 1.1,
        "AI_BLITZ_POWER_RATIO": 1.35,
        "AI_COOLDOWN": 5.0,
        "AI_MAX_EXPANSIONS_PER_TICK": 5,
        "AI_REAR_GUARD_MAX": 5,
        "AI_FRONT_LINE_RESERVE": 10,
        "AI_BREAKTHROUGH_CONCENTRATION": 0.5,
        "AI_MASSING_CHANCE": 0.07,
        "AI_MASSING_MIN_SURPLUS": 50,
        "AI_MASSING_TARGET_RATIO": 1.8,
        "NUCLEAR_LAUNCH_CHANCE": 0.1,
        "NUCLEAR_DOMINANCE_RATIO": 1,
    },
}

EMPIRES = [
    ["Terran Empire", (70, 170, 255), 0, 70],
    ["Crimson Dominion", (240, 80, 80), 0, 35],
    ["Emerald Empire", (90, 215, 125), 0, 85],
    ["Hand of the Void", (0, 0, 0), 3, 95],
    ["Solar Ascendancy", (245, 185, 65), 2, 60],
    ["Violet Directorate", (185, 105, 245), 4, 50],
    ["Rose Republic", (240, 110, 200), 2, 80],
    ["Cyan League", (80, 220, 220), 2, 75],
    ["Ember Coalition", (245, 135, 70), 2, 40],
    ["Sons of Purity", (255, 255, 255), 6, 25],
]

EMPIRE_LORE = {
    "Terran Empire": "Heirs of a Concord frontier depot, the Terrans descend from the clerks and archivists who fled the burning core carrying the last copy of the Concord Charter. Pragmatic and adaptable, they fight to unify a galaxy they alone still remember how to govern.",
    "Crimson Dominion": "Descended from the Concord's soldier-caste, marooned on rimward martial citadels when the fleets withdrew. Centuries of uninterrupted frontier war have made the Dominion the galaxy's most fearsome close-quarters fighters. They hold hesitation to be the one unforgivable sin.",
    "Emerald Empire": "Plant-humanoid symbiotes seeded from a forgotten quarantine world and botanical archive. The Emerald Empire spreads slowly, in tendrils, taking root in worlds no one else wants. They strike rarely — but a world they hold is a world grown over, and they are immovable once rooted.",
    "Hand of the Void": "Something fled outward past the rim when the starburners fell, and something came back. The Hand moves among the far fringe's oldest wrecks like librarians among shelves, and may be the only power alive that knows who fired the starburners. They do not expand. They do not explain. When they move, they move coreward.",
    "Solar Ascendancy": "Silicon minds uploaded into crystalline lattices by the organics who built them. The Ignis watched their makers go to war over a symbol and concluded that biology itself was the flaw. They harbor no hatred for the other empires — they simply intend to administrate them out of existence.",
    "Violet Directorate": "A distributed consciousness wearing millions of bodies. The Vex see the Regency Crisis as proof that many wills sharing one galaxy is a design error, and they fight on every front simultaneously as if they were one. They do not conquer the galaxy — they complete it, and consider it a gift.",
    "Rose Republic": "The Concord's diplomatic corps, inheritor of its corpse — legally speaking. A fractious democracy surrounded by militarists, the Lumin have become the core's most formidable defensive power precisely because they cannot decide, on schedule, to do anything else. They still propose a restored Concord. With elections.",
    "Cyan League": "Cartel-smugglers and freebooters who ran the blockades of the succession war, selling to all sides from berths no chart admitted existed. Centuries in the cracks of the core's fortresses made them its finest cartographers. They fight opportunistically, avoid fair fights, and hold that the galaxy needs open lanes, not emperors.",
    "Ember Coalition": "Volcanic-world laborers written off by the Concord as an economic loss — and lucky for it, for while their masters burned, the forgotten inherited the neighborhood. The Coalition raises leaders only to overthrow them, and its soldiers fight gloriously by the battalion. You cannot decapitate what has no permanent head.",
    "Sons of Purity": "Human purists who sealed themselves inside their fortress-district before the starburners fell, and emerged believing the fire had cleansed the galaxy for the faithful. The rimborn Terrans fled the burning with the law; the Sons hid from it in the light. Distant kin to the player — and their most devoted enemy. Fanatical, patient, never yielding consecrated ground.",
}

DIPLOMACY_INITIAL_MATRIX = (
    (100, -35, 25, 0, -20, -35, 35, 0, -15, -65),
    (-35, 100, -30, -20, -25, -40, -25, 0, -35, -45),
    (25, -30, 100, -15, -30, -40, 35, 15, -10, -45),
    (0, -20, -15, 100, -15, -25, 0, -15, -20, -50),
    (-20, -25, -30, -15, 100, -30, -15, 0, -25, -45),
    (-35, -40, -40, -25, -30, 100, -35, -25, -35, -50),
    (35, -25, 35, 0, -15, -35, 100, 25, -10, -45),
    (0, 0, 15, -15, 0, -25, 25, 100, -15, -35),
    (-15, -35, -10, -20, -25, -35, -10, -15, 100, -40),
    (-65, -45, -45, -50, -45, -50, -45, -35, -40, 100),
)

PERSONALITY_PROFILES = {
    "Terran Empire":       (60, 70, 60, 55, 55, 80, 35, 55, 50),
    "Crimson Dominion":    (95, 80, 55, 35, 80, 35, 65, 75, 20),
    "Emerald Empire":      (25, 55, 45, 90, 30, 80, 20, 60, 90),
    "Hand of the Void":    (40, 20, 80, 65, 45, 40, 75, 85, 85),
    "Solar Ascendancy":    (65, 85, 60, 60, 40, 60, 55, 70, 75),
    "Violet Directorate":  (85, 95, 65, 45, 70, 25, 70, 15, 35),
    "Rose Republic":       (20, 45, 40, 95, 25, 95, 15, 45, 80),
    "Cyan League":         (45, 60, 95, 40, 35, 85, 30, 30, 65),
    "Ember Coalition":     (75, 70, 80, 45, 85, 65, 45, 65, 25),
    "Sons of Purity":      (85, 55, 35, 85, 60, 20, 95, 80, 90),
}
