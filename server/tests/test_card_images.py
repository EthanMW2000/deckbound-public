import asyncio
from contextlib import closing
from urllib.parse import urlsplit

import httpx
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import card_images

PNG = b"\x89PNG\r\n\x1a\nmock-image"
SOURCE = "https://cmsassets.rgpub.io/card.png?accountingTag=RB"


def mock_upstream(monkeypatch, handler):
    async_client = httpx.AsyncClient
    monkeypatch.setattr(card_images.httpx, "AsyncClient",
                        lambda **kwargs: async_client(transport=httpx.MockTransport(handler), **kwargs))


def set_source(source, card_id="ogn-001"):
    from app import main
    with main.db() as conn:
        conn.execute("UPDATE cards SET img_url = ? WHERE id = ?", (source, card_id))


def test_card_api_serves_local_image_from_persistent_cache(client, alice, monkeypatch, tmp_path):
    from app import main
    calls = []

    def upstream(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=PNG, headers={"Content-Type": "image/png"})

    mock_upstream(monkeypatch, upstream)
    set_source(SOURCE)
    set_source(SOURCE, "ogn-002")
    headers, _ = alice
    origin = "https://deckbound.test"
    card = client.get(f"{origin}/api/cards/ogn-001", headers=headers).json()
    image_url = card["img_url"]
    assert urlsplit(image_url).netloc == "deckbound.test"
    assert urlsplit(image_url).path == "/api/card-images/ogn-001"
    assert calls == []

    response = client.get(image_url)
    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    cache_dir = tmp_path / "card-images"
    assert [p.read_bytes() for p in cache_dir.iterdir()] == [PNG]

    main.app.state.card_images = card_images.CardImageCache(cache_dir)
    assert client.get(image_url).content == PNG
    unversioned = client.get("/api/card-images/ogn-002")
    assert unversioned.content == PNG
    assert unversioned.headers["cache-control"] == "public, max-age=86400"
    assert calls == [SOURCE]

    set_source(SOURCE + "&revision=2")
    new_url = client.get(f"{origin}/api/cards/ogn-001", headers=headers).json()["img_url"]
    assert new_url != image_url
    stale = client.get(image_url)
    assert stale.content == PNG
    assert stale.headers["cache-control"] == "public, max-age=86400"
    fresh = client.get(new_url)
    assert fresh.content == PNG
    assert fresh.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert calls == [SOURCE, SOURCE + "&revision=2"]


def test_card_image_url_uses_forwarded_scheme(client, alice):
    headers, _ = alice
    proxy_app = ProxyHeadersMiddleware(client.app, trusted_hosts="*")
    headers = {**headers, "Host": "deckbound.example.com"}
    with closing(TestClient(proxy_app, base_url="http://127.0.0.1:8013")) as proxy:
        backend = proxy.get("/api/cards/ogn-001", headers=headers)
        response = proxy.get("/api/cards/ogn-001", headers={**headers, "X-Forwarded-Proto": "https"})
    assert backend.json()["img_url"].startswith("http://deckbound.example.com/")
    assert response.status_code == 200
    assert response.json()["img_url"].startswith("https://deckbound.example.com/api/card-images/ogn-001?")


def test_card_image_uses_only_catalog_sources(client, alice, monkeypatch, tmp_path):
    calls = []
    mock_upstream(monkeypatch, lambda request: calls.append(request.url))
    set_source("")
    headers, _ = alice
    assert client.get("/api/cards/ogn-001", headers=headers).json()["img_url"] == ""
    assert client.get("/api/card-images/ogn-001", params={"url": SOURCE}).status_code == 404
    assert client.get("/api/card-images/missing").status_code == 404
    assert client.get("/api/card-images/%2e%2e%2fdev.db").status_code == 404
    set_source("http://127.0.0.1/private.png")
    assert client.get("/api/card-images/ogn-001").status_code == 502
    assert calls == []
    assert not (tmp_path / "card-images").exists()


def test_failed_downloads_are_not_cached(client, monkeypatch, tmp_path):
    responses = iter([
        httpx.Response(302, headers={"Location": "https://rifthunt.com/other.png"}),
        httpx.Response(200, content=b"<html>", headers={"Content-Type": "text/html"}),
        httpx.Response(200, content=PNG * 2, headers={"Content-Type": "image/png"}),
        httpx.Response(200, content=PNG, headers={"Content-Type": "image/png"}),
    ])
    mock_upstream(monkeypatch, lambda _: next(responses))
    monkeypatch.setattr(card_images, "MAX_BYTES", len(PNG))
    set_source(SOURCE)

    for _ in range(3):
        assert client.get("/api/card-images/ogn-001").status_code == 502
        assert not (tmp_path / "card-images").exists()
    assert client.get("/api/card-images/ogn-001").content == PNG


def test_concurrent_misses_are_deduplicated_and_limited(monkeypatch, tmp_path):
    active = peak = 0
    calls = []

    async def upstream(request):
        nonlocal active, peak
        calls.append(str(request.url))
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1
        return httpx.Response(200, content=PNG, headers={"Content-Type": "image/png"})

    mock_upstream(monkeypatch, upstream)
    sources = [f"https://rifthunt.com/{i}.png" for i in range(12)]

    async def load():
        cache = card_images.CardImageCache(tmp_path)
        try:
            return await asyncio.gather(*(cache.get(url) for url in sources * 2))
        finally:
            await cache.aclose()

    results = asyncio.run(load())
    assert results[:len(sources)] == results[len(sources):]
    assert sorted(calls) == sorted(sources)
    assert 1 < peak <= card_images.MAX_DOWNLOADS


def test_pooled_client_reused_and_warm_preloads_uncached_only(monkeypatch, tmp_path):
    clients_created = 0
    calls = []
    real_async_client = httpx.AsyncClient

    def handler(request):
        url = str(request.url)
        calls.append(url)
        if url.endswith("broken.png"):
            return httpx.Response(500)
        return httpx.Response(200, content=PNG, headers={"Content-Type": "image/png"})

    def make_client(**kwargs):
        nonlocal clients_created
        clients_created += 1
        return real_async_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(card_images.httpx, "AsyncClient", make_client)

    async def run():
        cache = card_images.CardImageCache(tmp_path)
        try:
            await cache.get("https://rifthunt.com/already.png")
            downloaded, failed = await cache.warm([
                "https://rifthunt.com/already.png",
                "https://rifthunt.com/new-1.png",
                "https://rifthunt.com/new-1.png",
                "https://rifthunt.com/broken.png",
                "http://127.0.0.1/ignored.png",
                "",
            ])
            assert (downloaded, failed) == (1, 1)
            # Second warm should skip already-cached files and only retry broken.png
            downloaded2, failed2 = await cache.warm([
                "https://rifthunt.com/already.png",
                "https://rifthunt.com/new-1.png",
            ])
            assert (downloaded2, failed2) == (0, 0)
        finally:
            await cache.aclose()

    asyncio.run(run())
    assert clients_created == 1
    assert sorted(calls) == [
        "https://rifthunt.com/already.png",
        "https://rifthunt.com/broken.png",
        "https://rifthunt.com/new-1.png",
    ]


def test_warm_image_sources_includes_riftbound_and_used_magic_only(client, alice):
    from app import main
    headers, _ = alice
    with main.db() as conn:
        conn.execute(
            "INSERT INTO cards (id, game, printing_id, name, clean_name, type, rarity, set_code, set_name, img_url) "
            "VALUES ('mtg-owned', 'magic', 'mtg-owned', 'Sol Ring', 'Sol Ring', 'Artifact', 'Uncommon', 'c21', 'C21', "
            "'https://cards.scryfall.io/normal/sol.jpg')"
        )
        conn.execute(
            "INSERT INTO cards (id, game, printing_id, name, clean_name, type, rarity, set_code, set_name, img_url) "
            "VALUES ('mtg-deck', 'magic', 'mtg-deck', 'Arcane Signet', 'Arcane Signet', 'Artifact', 'Common', 'c21', 'C21', "
            "'https://cards.scryfall.io/normal/signet.jpg')"
        )
        conn.execute(
            "INSERT INTO cards (id, game, printing_id, name, clean_name, type, rarity, set_code, set_name, img_url) "
            "VALUES ('mtg-unused', 'magic', 'mtg-unused', 'Bulk Card', 'Bulk Card', 'Creature', 'Common', 'c21', 'C21', "
            "'https://cards.scryfall.io/normal/bulk.jpg')"
        )
    assert client.post("/api/copies", json={"card_id": "mtg-owned", "qty": 1}, headers=headers).status_code == 201
    r = client.post("/api/decks", json={
        "name": "EDH", "game": "magic", "format": "commander",
        "cards": [{"card_id": "mtg-deck", "zone": "main", "qty": 1}],
    }, headers=headers)
    assert r.status_code == 201

    sources = set(main._warm_image_sources())
    assert "https://img/ogn-001.png" in sources
    assert "https://cards.scryfall.io/normal/sol.jpg" in sources
    assert "https://cards.scryfall.io/normal/signet.jpg" in sources
    assert "https://cards.scryfall.io/normal/bulk.jpg" not in sources
