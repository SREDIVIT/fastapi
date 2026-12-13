# Validation Context

Pydantic validators can use validation context to apply checks that depend on the
current request. Configure `validation_context` on a `FastAPI` application or an
`APIRouter` with a synchronous callback that receives the request connection and
returns a mapping. FastAPI calls it once per request and passes the result to
Pydantic while validating request parameters and bodies, including those used by
dependencies and WebSockets.

For example, a validator can compare a submitted item name with the tenant in a
request header:

{* ../../docs_src/validation_context/tutorial001.py *}

When the callback isn't configured, FastAPI behaves as before and validators
receive no validation context. The callback context is only used for request
validation; response models are validated without it.
