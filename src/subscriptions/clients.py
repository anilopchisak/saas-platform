import httpx
from flask import current_app

from platform_http import correlation_headers


class TenantsUnavailable(Exception):
    pass


def tenant_exists(tenant_id: int) -> bool:
    base_url = current_app.config["TENANTS_SERVICE_URL"].rstrip("/")
    if not base_url:
        raise TenantsUnavailable

    try:
        response = httpx.get(
            f"{base_url}/api/v1/tenants/{tenant_id}",
            headers=correlation_headers(),
            timeout=current_app.config["REQUEST_TIMEOUT_SECONDS"],
        )
    except httpx.RequestError as error:
        raise TenantsUnavailable from error

    if response.status_code == 404:
        return False
    if response.status_code != 200:
        raise TenantsUnavailable
    return True
