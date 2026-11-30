import httpx

from .test_admission import clients as clients


async def test_camera_permission_only_on_guest_origin(clients):
    apps, guest, admin, monitor = clients
    for client, expected in [(guest, "camera=(self)"), (admin, "camera=()"), (monitor, "camera=()")]:
        response = await client.get("/")
        assert response.headers["permissions-policy"].startswith(expected + ",")
        assert "microphone=()" in response.headers["permissions-policy"]
        assert "geolocation=()" in response.headers["permissions-policy"]
        policy = response.headers["content-security-policy"]
        assert "script-src 'self';" in policy
        assert ("media-src 'self' blob:" in policy) == (client is guest)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=apps.tools), base_url="http://localhost") as tools:
        response = await tools.get("/")
        assert response.headers["permissions-policy"].startswith("camera=(),")


async def test_scanning_does_not_consume_one_use_invitation(clients):
    _, guest, _, monitor = clients
    display = (await monitor.get("/api/display")).json()
    key = display["lanes"][0]["invitation_url"].split("#key=")[1]
    for _ in range(2):
        assert (await guest.post("/api/invitation/check", json={"key": key})).status_code == 200
    assert (await guest.post("/api/join", json={"key": key, "name": "Scanner test"})).status_code == 201
    assert (await guest.post("/api/join", json={"key": key, "name": "Replay"})).status_code == 409
