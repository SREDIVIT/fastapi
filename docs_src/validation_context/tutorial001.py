from fastapi import FastAPI
from pydantic import BaseModel, ValidationInfo, field_validator


def get_validation_context(request):
    return {"tenant": request.headers.get("x-tenant", "")}


app = FastAPI(validation_context=get_validation_context)


class Item(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def name_must_start_with_tenant(cls, value: str, info: ValidationInfo) -> str:
        tenant = info.context["tenant"]
        if not value.startswith(f"{tenant}-"):
            raise ValueError("Item name must start with the request tenant")
        return value


@app.post("/items/")
async def create_item(item: Item):
    return item
