"""Small JSON-serializable contracts for source attempts and IMS verification."""
from typing import Literal, TypedDict

SCHEMA_VERSION = '1.0'
SupportStatus = Literal['SUPPORTED', 'NOT_SUPPORTED', 'AMBIGUOUS', 'NOT_APPLICABLE', 'NOT_RUN', 'ERROR']
Coverage = Literal['NONE', 'PARTIAL', 'FULL']
ExecutionStatus = Literal['COMPLETED', 'SKIPPED', 'NOT_RUN', 'ERROR']


class EvidenceRef(TypedDict):
    source_file: str
    source_sheet: str
    source_row: str


class EvidenceAttempt(TypedDict):
    schema_version: str
    ims_transaction_id: str
    source_id: str
    source_rules_version: str
    attempted: bool
    applicable: bool
    execution_status: ExecutionStatus
    support_status: SupportStatus
    coverage: Coverage
    reason_codes: list[str]
    relationship_refs: list[str]
    evidence_refs: list[EvidenceRef]
    detailed_result_ref: str


IMS_SCHEMA_VERSION = '1.0'


class IMSControl(TypedDict):
    control_id: str
    applicable: bool
    status: Literal['PASSED', 'FAILED', 'NOT_APPLICABLE']
    reason_codes: list[str]
    details: dict


class IMSOverallVerification(TypedDict):
    policy_version: str
    status: Literal['VERIFIED', 'UNRESOLVED']
    verification_basis: str | None
    blocking_reasons: list[str]
    relationship_refs: list[str]


class IMSVerificationRecord(TypedDict):
    schema_version: str
    run_id: str
    accounting_period: str
    ims_transaction_id: str
    ims_snapshot_ref: dict
    allocation_refs: list[dict]
    lifecycle: dict
    internal_controls: list[IMSControl]
    evidence_attempts: dict[str, EvidenceAttempt]
    overall_verification: IMSOverallVerification
    routing_complete: bool
    review: dict
