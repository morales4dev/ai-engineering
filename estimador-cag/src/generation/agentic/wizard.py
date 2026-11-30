"""Request contracts for using saved agent profiles in the RAG wizard."""

from pydantic import BaseModel, ConfigDict, Field

from generation.rag.wizard import StructureRequest


class AgentProfileSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: int | None = Field(default=None, ge=1)


class AgentHoursRequest(StructureRequest):
    profile_id: int | None = Field(default=None, ge=1)
