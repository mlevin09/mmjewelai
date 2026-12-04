"""Exact KB2 source/frame variants; never an L/F proof or a Knowledge1 release pin."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, JsonValue, StringConstraints, model_validator

from .clarification_state import Sha256, StrictEvidenceModel, evidence_hash
from .models_v1_1 import AnyDesignRevision

SOURCE_CONTRACT = "jewelai.kb2.native/1.0.0"


class Kb2Binding(StrictEvidenceModel):
    contract_version: str = "jewelai.kb2.input-binding/1.0.0"
    release_id: str
    manifest_checksum: str
    policy_revision_ids: tuple[str, ...] = Field(min_length=1)
    validation_profile_revision_ids: tuple[str, ...] = Field(min_length=1)
    lexical_sha256: str


class Kb2Frame(StrictEvidenceModel):
    source_contract: Literal["jewelai.kb2.native/1.0.0"] = SOURCE_CONTRACT
    first_turn_hash: Sha256
    round_hashes: tuple[Sha256, ...]
    revision_id: UUID
    revision_sha256: Sha256
    native_cycle_id: UUID | None
    sequence: int = Field(ge=0)
    history_root_sha256: Sha256

    @model_validator(mode="after")
    def real_cycle_identity(self):
        if (self.sequence == 0) != (self.native_cycle_id is None):
            raise ValueError("Only the derived initial frame has no actual native cycle")
        return self


class Kb2Command(StrictEvidenceModel):
    schema_version: Literal["4.0.0"]
    request_id: UUID
    message_id: UUID
    expected_head: Kb2Frame


class Kb2Answer(Kb2Command):
    decision: Literal["SELECT_OPTION", "ACCEPT", "REJECT", "SKIP", "UNKNOWN"]
    selected_option_id: str | None = None
    offer_id: Sha256 | None = None
    question_id: Sha256 | None = None


class Kb2Resume(Kb2Command):
    resume_kind: Literal["KEEP_RELEASE", "NATIVE"]
    cause_id: str


class Kb2Complete(Kb2Command):
    anything_else: Literal["YES", "NO"]


INLINE_SOURCE_MODE = "inline-content/1.0.0"


class Kb2InlineSource(StrictEvidenceModel):
    """An explicit additive transport member; legacy request defaults stay untouched."""

    source_mode: Literal["inline-content/1.0.0"]
    content: Annotated[
        str, StringConstraints(strict=True, min_length=1, max_length=4000, pattern=r"\S")
    ]


class Kb2InlineCommand(Kb2Command, Kb2InlineSource):
    pass


class Kb2InlineAnswer(Kb2Answer, Kb2InlineSource):
    pass


class Kb2InlineResume(Kb2Resume, Kb2InlineSource):
    pass


class Kb2InlineComplete(Kb2Complete, Kb2InlineSource):
    pass


class Kb2Detail(StrictEvidenceModel):
    target: str
    label: str
    value: JsonValue
    display_value: str | None = None


class Kb2QuestionOption(StrictEvidenceModel):
    id: str
    label: str


class Kb2Question(StrictEvidenceModel):
    id: str
    target: str
    text: str
    origin: Literal["policy", "model"]
    options: tuple[Kb2QuestionOption, ...]
    can_skip: bool


class Kb2State(StrictEvidenceModel):
    schema_version: Literal["4.0.0"] = "4.0.0"
    contract_profile: Literal["jewelai.kb2.native/1.0.0"] = SOURCE_CONTRACT
    current_frame: Kb2Frame
    knowledge_binding: Kb2Binding
    revision: AnyDesignRevision
    saved_details: tuple[Kb2Detail, ...]
    question: Kb2Question | None
    description: str
    unresolved: tuple[dict, ...]
    protection: tuple[dict, ...]
    pending: tuple[dict, ...]
    resumable: tuple[dict, ...]
    capabilities: dict[str, bool]

    @model_validator(mode="after")
    def bound_revision(self):
        if (
            self.current_frame.revision_id != self.revision.revision_id
            or self.current_frame.revision_sha256 != evidence_hash(self.revision)
        ):
            raise ValueError("KB2 state/frame revision mismatch")
        return self


class Kb2CommandResponse(StrictEvidenceModel):
    schema_version: Literal["4.0.0"] = "4.0.0"
    command_kind: Literal["CORRECTION", "ANSWER", "ADMISSION", "RESUME", "COMPLETE"]
    outcome: str
    committed_frame: Kb2Frame
    current_state: Kb2State
    replayed: bool

    @model_validator(mode="after")
    def bound_result(self):
        if self.committed_frame != self.current_state.current_frame:
            raise ValueError("KB2 command/result frame mismatch")
        return self


class Kb2Output(StrictEvidenceModel):
    schema_version: Literal["7.0.0"] = "7.0.0"
    contract_profile: Literal["jewelai.kb2.native/1.0.0"] = SOURCE_CONTRACT
    source_frame: Kb2Frame
    knowledge_binding: Kb2Binding
    canonical_revision: AnyDesignRevision
    description: str
    specification: tuple[Kb2Detail, ...]
    constraints: tuple[dict, ...]
    unresolved: tuple[dict, ...]
    rule_decision: dict
    readiness: Literal["BLOCKED", "READY", "READY_WITH_UNRESOLVED"]
    effective_revision: AnyDesignRevision
    completion_policy: dict | None
    completion_policy_sha256: Sha256 | None
    assumptions: tuple[dict, ...]
    omitted_targets: tuple[str, ...]
    prompt_text: str
    content_hash: Sha256

    @model_validator(mode="after")
    def bound_output(self):
        if (
            self.source_frame.revision_id != self.canonical_revision.revision_id
            or self.source_frame.revision_sha256 != evidence_hash(self.canonical_revision)
        ):
            raise ValueError("KB2 output/frame revision mismatch")
        if (
            self.effective_revision.revision_id != self.canonical_revision.revision_id
            or not self.assumptions
            and self.effective_revision != self.canonical_revision
        ):
            raise ValueError("KB2 effective overlay mismatch")
        if self.content_hash != evidence_hash(
            self.model_dump(
                mode="json", exclude={"content_hash", "schema_version", "contract_profile"}
            )
        ):
            raise ValueError("KB2 output integrity mismatch")
        return self


class Kb2CompletionRead(StrictEvidenceModel):
    schema_version: Literal["4.0.0"] = "4.0.0"
    status: Literal["EDITING", "FINAL"]
    current_frame: Kb2Frame
    command: Kb2CommandResponse | None
    final_output: Kb2Output | None

    @model_validator(mode="after")
    def bound_completion(self):
        if (self.status == "FINAL") != (self.final_output is not None):
            raise ValueError("KB2 completion status/output mismatch")
        if self.final_output is not None and self.final_output.source_frame != self.current_frame:
            raise ValueError("KB2 completion/output frame mismatch")
        if self.command is not None and self.command.committed_frame != self.current_frame:
            raise ValueError("KB2 completion/command frame mismatch")
        return self
