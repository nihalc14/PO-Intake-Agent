from pydantic import BaseModel


class ResolveLineRequest(BaseModel):
    selected_sku: str
