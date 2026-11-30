"""Health check."""

from fastapi import APIRouter


router = APIRouter()


@router.get("/health")
async def health_check():
    """ Health end point if it is reachable.
    """
    return {"status": "healthy", "service": "karectl-portal"}
