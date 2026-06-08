from fastapi import HTTPException, status


class AppHTTPException(HTTPException):
    def __init__(self, status_code: int, detail: str, code: str) -> None:
        super().__init__(status_code=status_code, detail={"detail": detail, "code": code})


def future_timestamp_error() -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_400_BAD_REQUEST,
        "timestamp is in the future",
        "future_timestamp",
    )


def stale_timestamp_error() -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_400_BAD_REQUEST,
        "timestamp is older than the last point in the series",
        "stale_timestamp",
    )


def source_not_found(name: str) -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_404_NOT_FOUND,
        f"source '{name}' not found",
        "source_not_found",
    )


def metric_not_found(name: str) -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_404_NOT_FOUND,
        f"metric '{name}' not found",
        "metric_not_found",
    )


def already_exists(entity: str, name: str) -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_409_CONFLICT,
        f"{entity} '{name}' already exists",
        f"{entity}_already_exists",
    )


def invalid_time_range_error() -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_400_BAD_REQUEST,
        "'from' must be less than or equal to 'to'",
        "invalid_time_range",
    )


def invalid_rule_params_error(detail: str = "invalid rule parameters") -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail,
        "invalid_rule_params",
    )


def invalid_alert_status_error() -> AppHTTPException:
    return AppHTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        "status must be 'open' or 'resolved'",
        "invalid_alert_status",
    )
