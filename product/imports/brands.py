"""Brand matching for supplier stock reports.

Supplier item names are free text such as ``TAPARIA DRILL BIT 10MM`` or
``ARMATURE FOR GRINDER KENYU KYP4-1200``.  We match a curated list of brand
names/aliases on word boundaries, preferring a match at the start of the name.
Anything we cannot match is left for staff review instead of inventing a brand
from the first word of the product name.
"""

import re

from brands.models import Brand, BrandAlias, normalize_brand_alias

# Canonical brand name -> aliases found in supplier descriptions.
# Keep this list explicit.  Unknown brands should be mapped by staff once in
# the import review screen; the mapping is then stored as a BrandAlias.
KNOWN_BRANDS = {
    "Taparia": ["taparia", "taparia tools"],
    "Tolsen": ["tolsen", "tolsen tools"],
    "iBELL": ["ibell", "i bell"],
    "Bosch": ["bosch"],
    "Makita": ["makita"],
    "DeWalt": ["dewalt", "de walt", "walt"],
    "Black+Decker": ["black decker", "blackdecker", "black + decker"],
    "Stanley": ["stanley"],
    "Ingco": ["ingco"],
    "Total": ["total"],
    "Bull": ["bull"],
    "Ace": ["ace"],
    "Kisankraft": ["kisankraft", "kisan kraft"],
    "Caltex": ["caltex"],
    "Yuri": ["yuri"],
    "Metso": ["metso"],
    "Global": ["global"],
    "Ultra": ["ultra"],
    "Eratek": ["eratek"],
    "Dayuri": ["dayuri"],
    "Tuqo": ["tuqo"],
    "Powertex": ["powertex"],
    "XtraPower": ["xtrapower", "xtra power"],
    "Supersteel": ["supersteel", "super steel"],
    "Eastman": ["eastman"],
    "Kenyu": ["kenyu"],
    "Lulu": ["lulu"],
    "Pumpkin": ["pumpkin"],
    "HiKOKI": ["hikoki", "hi kok"],
    "Powerbilt": ["powerbilt", "power bilt"],
    "Akari": ["akari"],
    "Dongcheng": ["dongcheng"],
    "Emtex": ["emtex"],
    "Tata": ["tata", "tata agrico"],
    "Ruhi": ["ruhi"],
    "OMR": ["omr"],
    "Ideal": ["ideal"],
    "Honda": ["honda"],
    "Karcher": ["karcher"],
    "Panasonic": ["panasonic"],
    "CUMI": ["cumi"],
    "Grindwell": ["grindwell"],
    "SKF": ["skf"],
    "NTN": ["ntn"],
    "NSK": ["nsk"],
    "FAG": ["fag"],
    "Timken": ["timken"],
    "Gates": ["gates"],
    "Fenner": ["fenner"],
    "3M": ["3m"],
    "JCB": ["jcb"],
    "Endico": ["endico"],
    "Bullwark": ["bullwark"],
    "CHL": ["chl"],
    "Gowri": ["gowri"],
    "Powermatic": ["powermatic"],
    "SAI": ["sai"],
    "Mecano": ["mecano"],
    "Araldite": ["araldite"],
    "Nirmala": ["nirmala"],
    "Lasertech": ["lasertech"],
    "Rainbow": ["rainbow", "rain bow"],
    "Eternity": ["eternity"],
    "Stihl": ["stihl", "sthil"],
    "Polymak": ["polymak"],
    "Freemans": ["freemans"],
    "ABRO": ["abro"],
    "Jainson": ["jainson", "jainsons"],
    "Vikrant": ["vikrant"],
    "Arjun": ["arjun"],
    "Trishul": ["trishul", "trishol"],
    "Swami": ["swami"],
    "Govind": ["govind"],
    "Singh": ["singh"],
    "Everest": ["everest"],
    "Yess Are": ["yess are", "yess"],
    "Alkon": ["alkon"],
    "Omni": ["omni"],
    "Rajagro": ["rajagro"],
    "Sensh": ["sensh"],
    "UltraFast": ["ultrafast", "e-ultrafast"],
    "Velmoc": ["velmoc"],
    "Lyka": ["lyka"],
    "Python": ["python"],
    "Arabana": ["arabana"],
    "Microjet": ["microjet"],
    "Khaithan": ["khaithan"],
    "Fevicol": ["fevicol"],
    "Kumar": ["kumar"],
    "Sharp": ["sharp"],
}

# Brands whose names are also ordinary English words.  A match away from the
# start of the description is kept but marked low-confidence for review.
AMBIGUOUS_BRANDS = {
    normalize_brand_alias(name)
    for name in ("Total", "Ultra", "Global", "Ace", "Bull", "Ideal", "Lulu")
}

_TOKEN_RE = re.compile(r"[A-Z0-9]+")


def _tokens(value: str) -> list[str]:
    return _TOKEN_RE.findall((value or "").upper())


class BrandMatcher:
    """Match brand names/aliases against tokenised item descriptions."""

    def __init__(self):
        # normalized alias -> (brand name or Brand, source label, alias tokens)
        self._aliases: dict[str, tuple[object, str, list[str]]] = {}
        self._cache: dict[str, tuple[Brand | None, str, float, str]] = {}
        self._db_brands: dict[str, Brand] = {}

        for brand in Brand.objects.all():
            key = normalize_brand_alias(brand.name)
            self._db_brands[key] = brand
            self._aliases[key] = (brand, "name", self._alias_tokens(brand.name))

        for alias in BrandAlias.objects.select_related("brand").all():
            self._aliases[alias.normalized] = (
                alias.brand,
                "alias",
                self._alias_tokens(alias.alias),
            )

        for canonical, aliases in KNOWN_BRANDS.items():
            for alias in aliases:
                key = normalize_brand_alias(alias)
                # An explicit database alias always wins over the built-in list.
                if key not in self._aliases:
                    self._aliases[key] = (
                        canonical,
                        "catalogue",
                        self._alias_tokens(alias),
                    )

    @staticmethod
    def _alias_tokens(alias: str) -> list[str]:
        return [normalize_brand_alias(token) for token in _tokens(alias) if token]

    def _get_brand(self, target) -> Brand | None:
        if isinstance(target, Brand):
            return target

        key = normalize_brand_alias(target)
        if key in self._db_brands:
            return self._db_brands[key]

        brand = Brand.objects.filter(name__iexact=target).first()
        if brand is None:
            brand = Brand.objects.create(name=target)
        self._db_brands[key] = brand
        return brand

    def match(self, name: str):
        """Return ``(brand, matched_alias, confidence, source)``.

        ``brand`` is ``None`` when nothing matched.  Matching is done on token
        boundaries so ``ACE`` does not match inside ``FACE``.
        """
        if not name:
            return None, "", 0.0, ""

        if name in self._cache:
            return self._cache[name]

        tokens = _tokens(name)
        token_keys = [normalize_brand_alias(token) for token in tokens]

        best = None  # (sort_key, alias, target, source, position, length)
        for alias_key, (target, source, alias_tokens) in self._aliases.items():
            if not alias_key or not alias_tokens:
                continue

            width = len(alias_tokens)
            for index in range(0, len(tokens) - width + 1):
                if token_keys[index : index + width] != alias_tokens:
                    continue

                canonical_key = normalize_brand_alias(
                    target if isinstance(target, str) else target.name
                )
                confident = index == 0 or canonical_key not in AMBIGUOUS_BRANDS
                confidence = 1.0 if index == 0 else (0.8 if confident else 0.55)

                # Prefer: start-of-name, longer alias, then higher confidence.
                sort_key = (index == 0, width, confidence)
                if best is None or sort_key > best[0]:
                    best = (
                        sort_key,
                        alias_key,
                        target,
                        source,
                        index,
                        width,
                        confidence,
                    )

        if best is None:
            result = (None, "", 0.0, "")
            self._cache[name] = result
            return result

        _, alias_key, target, source, _index, _width, confidence = best
        brand = self._get_brand(target)
        result = (brand, alias_key, confidence, source)
        self._cache[name] = result
        return result


# Common product nouns/adjectives that are not brands.  The review screen
# should show unknown *brand-like* prefixes, not a wall of "ARMATURE",
# "SWITCH", "BEARING" groups.
GENERIC_PREFIXES = {
    "ALLENKEY", "ALUMINIUM", "ANGLE", "ARMATURE", "BALL", "BATTERY", "BEARING",
    "BELT", "BLACK", "BLADE", "BLOWER", "BODY", "BOLT", "BRASS", "BRUSH",
    "BULLET", "BUSH", "CABLE", "CARBON", "CARBURATOR", "CARWASHER", "CHAIN",
    "CHAINSAW", "CHARGER", "CHISEL", "CHUCK", "CIRCLIP", "CLEAR", "CLUTCH",
    "COMBINATION", "COMPRESSOR", "CONCRETE", "CONNECTER", "CONNECTING",
    "COPPER", "CORDLESS", "CORE", "COVER", "CRANK", "CUTTING", "CYLINDER",
    "DEMOLITION", "DOUBLE", "DUST", "EARTH", "ELECTRIC", "EXTENTION", "FAN",
    "FIELD", "FILTER", "FITTINGS", "FLAT", "FLEXIBLE", "FOAM", "FRONT", "FUEL",
    "GARDEN", "GASKET", "GATE", "GEAR", "GLASS", "GLOUSE", "GREASE", "GREEN",
    "GRINDER", "GUIDE", "HALF", "HAMMER", "HAND", "HANDLE", "HEAD", "HEAVY",
    "HINGES", "HOLE", "HOLDER", "HOSE", "HOUSING", "HYDRAULIC", "IMPACT",
    "JACK", "KNIFE", "KNOB", "LANCE", "LOCK", "LONG", "MARBLE", "METAL",
    "MINI", "MOTOR", "MULTI", "NAIL", "NEEDLE", "NIPPLE", "NOZZLE", "NYLON",
    "OIL", "ORING", "OUTLET", "PACKING", "PAINT", "PATTA", "PETROL", "PICK",
    "PIDI", "PIPE", "PISTON", "PLANNER", "PLASTIC", "PLUG", "PLUNGER",
    "POWER", "PRESSURE", "PUMP", "PUTTY", "RATCHET", "RENTAL", "RING", "ROPE",
    "ROTARY", "ROUND", "ROUTER", "RUBBER", "SAFETY", "SAFTY", "SANDER",
    "SANDING", "SCREW", "SEAL", "SELF", "SHAMPOO", "SIDE", "SLEDGE", "SOCKET",
    "SPANNER", "SPARE", "SPEED", "SPINDLE", "SPIRIT", "SPRAY", "SPRING",
    "SQUARE", "STAR", "STARTER", "STATOR", "STEEL", "SUPER", "SWITCH", "TANK",
    "TAPE", "TESTER", "THREAD", "THRUST", "TILE", "TOOL", "TRIGGER", "TRIMMER",
    "TROLLY", "TUBE", "TURBO", "TYRE", "VACCUM", "VALVE", "VIBRATOR", "WALL",
    "WASHER", "WATER", "WELDING", "WHEEL", "WHITE", "WIND", "WIRE", "WOOD",
    "SS", "BC", "BC3", "SDS", "PVC", "TCT", "CUMI",
    "AIR", "ADAPTER", "ADAPTOR", "ADJUSTABLE", "BILL", "CAPASITER", "COACH",
    "COCONUT", "CRIMPING", "CUP", "DOG", "DRILL", "DRY", "FIBER", "GAS",
    "GRANITE", "HAMMERING", "KARANDI", "NUT", "PAD", "REDUCER", "SOLDERING",
    "SOLAR", "SPADE", "SPARK", "TARPA", "TELESCOPIC", "THOTTI", "TIG",
    "TROWELS", "WEED", "ANCHOR", "AIRLESS", "BAR", "BASE", "BEND", "CAR",
    "CHAIR", "CLAW", "COMPACT", "COTTON", "FAN", "GUN", "HEX", "HSS",
    "MASONARY", "MOUTH", "NRV", "QRC", "RAIN", "SCAFOLDING", "SHORT", "SHOVEL",
    "SICKLE", "SILICON", "STRAIGHT", "SUCTION", "TAP", "TONGUE", "VELCRO", "WELL",
}


def candidate_prefix(name: str) -> str:
    """First token, used to group unmatched rows in the review UI."""
    tokens = [tok for tok in (name or "").split() if tok]
    if not tokens:
        return ""
    first = re.sub(r"[^A-Z0-9]", "", tokens[0].upper())
    return first[:120]


def is_review_candidate(candidate: str) -> bool:
    """Only surface plausible brand prefixes, not generic product nouns."""
    if not candidate:
        return False
    if not candidate.isalpha():
        return False
    return len(candidate) >= 3 and candidate not in GENERIC_PREFIXES


def save_alias(brand: Brand, alias: str) -> BrandAlias | None:
    """Persist an alias, ignoring blank/duplicate values."""
    normalized = normalize_brand_alias(alias)
    if not normalized:
        return None
    existing = BrandAlias.objects.filter(normalized=normalized).first()
    if existing:
        if existing.brand_id != brand.pk:
            existing.brand = brand
            existing.alias = alias
            existing.save(update_fields=["brand", "alias"])
        return existing
    return BrandAlias.objects.create(brand=brand, alias=alias)
