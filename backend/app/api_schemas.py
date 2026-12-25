from pydantic import BaseModel, Field

class RepositoryValidationRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)

class RepositoryValidationResponse(BaseModel):
    valid: bool
    owner: str
    name: str
    canonical_url: str
    full_name: str
    description: str | None = None
    default_branch: str | None = None
    visibility: str
    private: bool
    stars: int
    forks: int
    watchers: int
    open_issues: int
    language: str | None = None
    html_url: str
    created_at: str | None = None
    updated_at: str | None = None
    message: str


class RepositoryComparisonRequest(BaseModel):
    repository_a: str = Field(min_length=1, max_length=2048)
    repository_b: str = Field(min_length=1, max_length=2048)

class ExplainerRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
