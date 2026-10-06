"""Hand-written checks for the realestate-specific API rules (ranges, URL, price per acre)."""
URL = "/api/v1/properties"


def test_location_price_and_url_rules(client, member, token_for):
    hm = token_for(member)
    ok = {"name": "Test parcel", "price": 100000, "acreage": 4, "latitude": 38.5, "longitude": -122.2,
          "listing_url": "https://example.com/x"}
    r = client.post(URL, json=ok, headers=hm)
    assert r.status_code == 201 and r.json["status"] == "new", r.json
    for field, bad in (("latitude", 91), ("longitude", -181), ("price", -1), ("acreage", -0.5),
                       ("listing_url", "not a url"), ("status", "sold")):
        r = client.post(URL, json={**ok, field: bad}, headers=hm)
        assert r.status_code == 422 and field in r.json["errors"]["json"], (field, r.json)


def test_price_per_acre(app):
    from platform_app.apps.realestate.models.property import Property
    assert Property(name="x", price=300000.0, acreage=12.0).price_per_acre == 25000.0
    assert Property(name="x", price=300000.0, acreage=0.0).price_per_acre is None
    assert Property(name="x", acreage=3.0).price_per_acre is None
