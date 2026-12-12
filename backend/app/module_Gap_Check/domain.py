from enum import Enum


class NextAction(str, Enum):
    PROCEED = "proceed"
    RETURN_TO_SEARCH = "return_to_search"
    RETURN_TO_A1 = "return_to_a1"
    CREATE_DRAFT = "create_draft"


class GapCheckConflict(ValueError):
    pass
