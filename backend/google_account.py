"""The backend's own Google account on Cloud Run, which it signs its requests to
Google's APIs with: the client for them, and an access token from the metadata server.
It holds no key."""

import httpx

# Where Cloud Run tells a service about its own account.
ACCOUNT = (
    "http://metadata.google.internal/computeMetadata/v1/instance/"
    "service-accounts/default"
)
TIMEOUT = 5

google = httpx.Client(timeout=TIMEOUT)


def signed() -> dict[str, str]:
    """The header that signs a request to a Google API as the backend's account."""
    response = google.get(f"{ACCOUNT}/token", headers={"Metadata-Flavor": "Google"})
    token = response.raise_for_status().json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
