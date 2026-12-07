"""Structured API exception handling for Domain and Validation errors."""

from __future__ import annotations

from typing import Any

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from domain.entities import DomainRejectionError
from domain.invariants import SafetyInvariantViolation


class JunctionNotFoundError(Exception):
    def __init__(self, junction_id: str) -> None:
        self.junction_id = junction_id
        super().__init__(f"Junction '{junction_id}' not found.")


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, JunctionNotFoundError):
        return Response(
            {
                "error": {
                    "code": "JUNCTION_NOT_FOUND",
                    "message": str(exc),
                }
            },
            status=status.HTTP_404_NOT_FOUND,
        )

    if isinstance(exc, DomainRejectionError):
        return Response(
            {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                }
            },
            status=exc.http_status,
        )

    if isinstance(exc, SafetyInvariantViolation):
        return Response(
            {
                "error": {
                    "code": "SAFETY_INVARIANT_VIOLATION",
                    "message": str(exc),
                }
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    response = exception_handler(exc, context)
    if response is not None:
        return Response(
            {
                "error": {
                    "code": "VALIDATION_ERROR"
                    if response.status_code == status.HTTP_400_BAD_REQUEST
                    else "API_ERROR",
                    "message": "Invalid request payload or parameters.",
                    "details": response.data,
                }
            },
            status=response.status_code,
        )
    return None
