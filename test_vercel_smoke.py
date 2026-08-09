from fastapi.testclient import TestClient

from api.index import app

client = TestClient(app)
route_paths = {route.path for route in app.routes}
expected_paths = {
    "/api/health",
    "/api/config",
    "/api/scrape",
    "/api/report",
    "/api/audit",
    "/api/advanced",
    "/api/outreach/prepare",
    "/api/outreach/send",
    "/api/airtable/verify",
    "/api/airtable/count",
    "/api/airtable/sync",
    "/api/followups/load",
    "/api/followups/save",
    "/api/followups/send",
    "/api/followups/replied",
}
assert expected_paths <= route_paths, sorted(expected_paths - route_paths)

health = client.get("/api/health")
assert health.status_code == 200, health.text
assert health.json()["streamlit_entrypoint"] is False

config = client.get("/api/config")
assert config.status_code == 200, config.text
assert "configured" in config.json()

empty_audit = client.post("/api/audit", json={"leads": [], "source": "live"})
assert empty_audit.status_code == 200, empty_audit.text
assert empty_audit.json()["audits"] == []

invalid_scrape = client.post("/api/scrape", json={"keyword": ""})
assert invalid_scrape.status_code == 422, invalid_scrape.text

invalid_advanced = client.post("/api/advanced", json={"country": ""})
assert invalid_advanced.status_code == 422, invalid_advanced.text

print("Vercel API smoke tests passed")
