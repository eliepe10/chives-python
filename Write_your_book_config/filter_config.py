"""
Chives | Campaign Filter Configuration

Client: Blooming Scribe Media
Campaign: Write Your Book Challenge (WYBC)
Target: Marcus/Martha Dream Customer Avatar

Purpose:
Define Apollo search filters for established owner-operators
and professionals with earned subject-matter expertise
and credible purchasing power.
"""

from copy import deepcopy
print('DEV: filter_config says: "hello from filter_config.py!"')

# ============================================================
# SHARED FILTERS
# ============================================================

BASE_FILTERS = {
    "person_locations[]": [
        "United States",
    ],

    "include_similar_titles": "false",

    "contact_email_status[]": [
        "verified",
    ],

    "person_not_titles[]": [
        "intern",
        "student",
        "apprentice",
        "junior engineer",
        "junior consultant",
        "graduate assistant",
        "research assistant",
    ],
}


# ============================================================
# BUSINESS REVENUE
# ============================================================

REVENUE_FILTERS = {
    "revenue_range[min]": 100000,
    "revenue_range[max]": 1000000,
}


# ============================================================
# BUSINESS OWNERSHIP TITLES
# ============================================================

OWNER_TITLES = [
    "owner",
    "business owner",
    "small business owner",
    "founder",
    "co-founder",
    "owner operator",
    "owner-operator",
    "president",
    "CEO",
    "chief executive officer",
    "managing partner",
    "managing director",
    "proprietor",
    "principal",
]


# ============================================================
# CAMPAIGN SEARCH SEGMENTS
# ============================================================

SEARCH_FILTERS = {

    # --------------------------------------------------------
    # 01. AGRICULTURE AND FARMING
    # --------------------------------------------------------

    "agriculture": {
        **BASE_FILTERS,
        **REVENUE_FILTERS,

        "person_titles[]": OWNER_TITLES + [
            "farmer",
            "farm owner",
            "farm operator",
            "farm manager",
            "grower",
            "commercial grower",
            "hydroponic grower",
            "greenhouse owner",
            "greenhouse operator",
            "nursery owner",
            "agricultural consultant",
        ],

        "organization_naics_codes[]": [
            "111",
            "1151",
        ],
    },


    # --------------------------------------------------------
    # 02. LIVESTOCK, POULTRY AND EQUINE
    # --------------------------------------------------------

    "livestock": {
        **BASE_FILTERS,
        **REVENUE_FILTERS,

        "person_titles[]": OWNER_TITLES + [
            "rancher",
            "ranch owner",
            "ranch manager",
            "livestock producer",
            "poultry farmer",
            "poultry producer",
            "breeder",
            "horse trainer",
            "equine professional",
            "stable owner",
            "dairy farmer",
        ],

        "organization_naics_codes[]": [
            "112",
            "1152",
        ],
    },


    # --------------------------------------------------------
    # 03. CONSTRUCTION AND SKILLED TRADES
    # --------------------------------------------------------

    "trades": {
        **BASE_FILTERS,
        **REVENUE_FILTERS,

        "person_titles[]": OWNER_TITLES + [
            "general contractor",
            "master electrician",
            "electrical contractor",
            "master plumber",
            "plumbing contractor",
            "HVAC contractor",
            "roofing contractor",
            "building contractor",
            "construction manager",
            "master carpenter",
            "custom home builder",
        ],

        "organization_naics_codes[]": [
            "236",
            "237",
            "238",
        ],
    },


    # --------------------------------------------------------
    # 04. LOCAL SERVICE BUSINESSES
    # --------------------------------------------------------

    "local_services": {
        **BASE_FILTERS,
        **REVENUE_FILTERS,

        "person_titles[]": OWNER_TITLES + [
            "landscape contractor",
            "landscape designer",
            "arborist",
            "service business owner",
            "property management owner",
            "automotive shop owner",
            "mechanic shop owner",
        ],

        "organization_naics_codes[]": [
            "5617",
            "53131",
            "811",
            "812",
        ],
    },


    # --------------------------------------------------------
    # 05. ENGINEERING AND TECHNICAL SERVICES
    # --------------------------------------------------------

    "technical_businesses": {
        **BASE_FILTERS,
        **REVENUE_FILTERS,

        "person_titles[]": OWNER_TITLES + [
            "principal engineer",
            "chief engineer",
            "consulting engineer",
            "technical director",
            "engineering consultant",
            "professional engineer",
            "systems engineering consultant",
        ],

        "organization_naics_codes[]": [
            "5413",
            "5415",
            "5416",
            "5419",
        ],
    },


    # --------------------------------------------------------
    # 06. MANUFACTURING AND INDUSTRIAL OPERATIONS
    # --------------------------------------------------------

    "manufacturing": {
        **BASE_FILTERS,
        **REVENUE_FILTERS,

        "person_titles[]": OWNER_TITLES + [
            "manufacturing consultant",
            "industrial consultant",
            "operations director",
            "manufacturing director",
            "plant manager",
            "production manager",
        ],

        "organization_naics_codes[]": [
            "31-33",
        ],
    },


    # --------------------------------------------------------
    # 07. INDEPENDENT CONSULTANTS
    # --------------------------------------------------------

    "consultants": {
        **BASE_FILTERS,

        "person_titles[]": [
            "independent consultant",
            "principal consultant",
            "senior consultant",
            "management consultant",
            "technical consultant",
            "business consultant",
            "operations consultant",
            "strategy consultant",
            "agricultural consultant",
            "environmental consultant",
            "engineering consultant",
            "founder",
            "managing partner",
            "consulting engineer",
        ],

        "organization_naics_codes[]": [
            "5413",
            "5416",
            "5419",
        ],
    },


    # --------------------------------------------------------
    # 08. ESTABLISHED TECHNICAL PROFESSIONALS
    # --------------------------------------------------------

    "senior_professionals": {
        **BASE_FILTERS,

        "person_titles[]": [
            "principal engineer",
            "chief engineer",
            "senior engineer",
            "staff engineer",
            "senior staff engineer",
            "distinguished engineer",
            "engineering fellow",
            "engineering director",
            "director of engineering",
            "technical director",
            "chief technology officer",
            "chief operating officer",
            "principal architect",
            "senior architect",
            "subject matter expert",
            "principal technologist",
        ],
    },


    # --------------------------------------------------------
    # 09. SCIENCE AND RESEARCH
    # --------------------------------------------------------

    "research": {
        **BASE_FILTERS,

        "person_titles[]": [
            "principal scientist",
            "senior scientist",
            "chief scientist",
            "research director",
            "director of research",
            "research scientist",
            "principal investigator",
            "senior researcher",
            "research professor",
            "agronomist",
            "senior agronomist",
            "horticulturist",
            "soil scientist",
            "environmental scientist",
            "research fellow",
            "chief scientific officer",
        ],
    },


    # --------------------------------------------------------
    # 10. INDEPENDENT PROFESSIONAL PRACTICES
    # --------------------------------------------------------

    "professional_practices": {
        **BASE_FILTERS,

        "person_titles[]": OWNER_TITLES + [
            "practice owner",
            "practice founder",
            "medical director",
            "veterinarian",
            "dentist",
            "physical therapist",
            "chiropractor",
            "architect",
            "managing physician",
            "certified public accountant",
            "managing attorney",
            "principal attorney",
        ],

        "organization_naics_codes[]": [
            "621",
            "5411",
            "5412",
            "5413",
            "54194",
        ],
    },


    # --------------------------------------------------------
    # 11. EDUCATION AND PROFESSIONAL TRAINING
    # --------------------------------------------------------

    "education": {
        **BASE_FILTERS,

        "person_titles[]": [
            "professor",
            "associate professor",
            "department chair",
            "training director",
            "director of training",
            "technical trainer",
            "professional educator",
            "education consultant",
            "corporate trainer",
            "instructional consultant",
            "extension specialist",
            "extension educator",
        ],
    },


    # --------------------------------------------------------
    # 12. ESTABLISHED EXECUTIVES
    # --------------------------------------------------------

    "executives": {
        **BASE_FILTERS,

        "person_titles[]": [
            "chief executive officer",
            "chief operating officer",
            "chief technology officer",
            "chief scientific officer",
            "executive director",
            "managing director",
            "director of operations",
            "vice president of operations",
            "vice president of engineering",
            "vice president of research",
            "general manager",
        ],
    },


    # --------------------------------------------------------
    # 13. OWNER DISCOVERY WITHOUT REVENUE RESTRICTIONS
    #
    # Captures established businesses whose revenue is
    # unknown or outside the primary targeting range.
    # Purchasing power must be evaluated during research.
    # --------------------------------------------------------

    "owner_discovery": {
        **BASE_FILTERS,

        "person_titles[]": OWNER_TITLES,

        "organization_naics_codes[]": [
            "11",
            "23",
            "31-33",
            "541",
            "5617",
            "611",
            "621",
            "811",
            "812",
        ],
    },


    # --------------------------------------------------------
    # 14. INDEPENDENT PRACTICAL EXPERTS
    #
    # Captures specialists who may lack conventional
    # business titles or complete company data.
    # --------------------------------------------------------

    "practical_experts": {
        **BASE_FILTERS,

        "person_titles[]": [
            "master electrician",
            "master plumber",
            "master carpenter",
            "master mechanic",
            "professional engineer",
            "agricultural consultant",
            "hydroponic grower",
            "commercial grower",
            "farmer",
            "rancher",
            "livestock producer",
            "horse trainer",
            "equine professional",
            "arborist",
            "independent researcher",
            "independent consultant",
        ],
    },
}


# ============================================================
# CONFIGURATION ACCESS
# ============================================================

def get_filters(segment):
    """Return an independent copy of one search segment."""

    if segment not in SEARCH_FILTERS:
        raise ValueError(
            f"Unknown search segment: {segment}. "
            f"Available segments: {', '.join(SEARCH_FILTERS)}"
        )

    return deepcopy(SEARCH_FILTERS[segment])


def get_segments():
    """Return all available search segment names."""

    return list(SEARCH_FILTERS.keys())


def get_all_filters():
    """Return an independent copy of all search segments."""

    return deepcopy(SEARCH_FILTERS)