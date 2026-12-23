'''Run kind determines publication eligibility independently of execution status.'''

from enum import StrEnum


class OntologyRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class OntologyRunKind(StrEnum):
    REFRESH = "refresh"
    VALIDATION = "validation"
    REPLAY = "replay"
