from pydantic import BaseModel, Field


class ConversationCreate(BaseModel):
    title: str = Field(default="New Conversation", min_length=1, max_length=200)


class RunCreate(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)


class AgentPermissionUpdate(BaseModel):
    agent_key: str = Field(min_length=2, max_length=80)
    is_enabled: bool
    granted_scopes: list[str] = Field(default_factory=list)
