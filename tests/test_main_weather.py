import io
import json

from app.main import WEATHER_CACHE, get_weather


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_get_weather_geocodes_postcode_and_reads_current(monkeypatch):
    WEATHER_CACHE.clear()
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request)
        if "nominatim.openstreetmap.org" in request.full_url:
            return FakeResponse([{
                "lat": "51.2220911",
                "lon": "6.8112656",
                "name": "40233",
                "address": {"city": "Düsseldorf", "suburb": "Flingern Süd"},
            }])
        return FakeResponse({
            "current": {
                "temperature_2m": 9.7,
                "weather_code": 51,
            },
        })

    monkeypatch.setattr("app.main.urlopen", fake_urlopen)

    result = get_weather("40233")

    assert result == {
        "place": "Düsseldorf",
        "temperature": 10,
        "description": "Nieselregen",
    }
    assert len(calls) == 2
    assert "nominatim.openstreetmap.org" in calls[0].full_url
    assert "latitude=51.2220911" in calls[1].full_url


def test_get_weather_rejects_invalid_postcode_without_request(monkeypatch):
    def fail_urlopen(*args, **kwargs):
        raise AssertionError("urlopen darf nicht aufgerufen werden")

    monkeypatch.setattr("app.main.urlopen", fail_urlopen)

    assert get_weather("Düsseldorf") is None
