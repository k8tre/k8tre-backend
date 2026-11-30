"""HTTPException handler (401 renders the error page)."""

from fastapi import Request
from fastapi import HTTPException as FastAPIHTTPException
from fastapi.responses import JSONResponse

from portal.templating import templates


async def custom_http_exception_handler(request: Request, exc: FastAPIHTTPException):
    """ Custom error handler for the Fast API
    """
    if exc.status_code == 401:
        return templates.TemplateResponse(
            request,
            "error.html",
            {"error": "You are not authenticated. Please login to continue."},
            status_code=401
        )

    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc.detail)}
    )
