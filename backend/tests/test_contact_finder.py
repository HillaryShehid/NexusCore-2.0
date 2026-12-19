from app.services.contact_finder import find_contacts, google_maps_lookup


def _fake_site_fetch(pages):
    def fetch(url, **kwargs):
        target = url.rstrip("/") or url
        for key, value in pages.items():
            if target == key.rstrip("/"):
                return value
        raise AssertionError(f"Unexpected fetch: {url}")

    return fetch


def test_find_contacts_collects_every_public_contact_route():
    pages = {
        "https://maplebakery.ca/": (
            "https://maplebakery.ca/",
            """<html><head><title>Maple Bakery | Toronto</title></head><body>
            <a href="/contact">Contact us</a>
            <a href="/about">About the bakery</a>
            <footer>
              <a href="mailto:hello@maplebakery.ca">Email</a>
              <a href="tel:+14165550100">Call</a>
              <a href="https://www.facebook.com/maplebakery">Facebook</a>
              <a href="https://www.instagram.com/maplebakery">Instagram</a>
              <p>123 Maple St, Toronto, ON M5V 1A1</p>
            </footer></body></html>""",
        ),
        "https://maplebakery.ca/contact": (
            "https://maplebakery.ca/contact",
            """<html><head><title>Contact Maple Bakery</title></head><body>
            <form action="/contact" method="post">
              <input type="email" name="email">
              <textarea name="message"></textarea>
              <button type="submit">Send</button>
            </form>
            <p>Questions? orders@maplebakery.ca</p></body></html>""",
        ),
        "https://maplebakery.ca/about": (
            "https://maplebakery.ca/about",
            """<html><head><title>About Maple Bakery</title></head><body>
            <p>Owner: Jane Doe</p>
            <p>We bake fresh bread every morning in Toronto.</p></body></html>""",
        ),
    }
    contacts = find_contacts(
        "Maple Bakery",
        website="https://maplebakery.ca/",
        city="Toronto",
        niche="bakeries",
        fetch=_fake_site_fetch(pages),
        use_maps=False,
        use_search=False,
    )
    assert "hello@maplebakery.ca" in contacts.emails
    assert "orders@maplebakery.ca" in contacts.emails
    assert any("416" in phone for phone in contacts.phones)
    assert contacts.contact_form_url == "https://maplebakery.ca/contact"
    assert contacts.contact_page_url == "https://maplebakery.ca/contact"
    assert contacts.socials["facebook"] == "https://www.facebook.com/maplebakery"
    assert contacts.socials["instagram"] == "https://www.instagram.com/maplebakery"
    assert contacts.owner_name == "Jane Doe"
    assert contacts.address
    assert contacts.has_any


def test_find_contacts_keeps_maps_phone_and_address_when_site_is_unrelated():
    raw_maps = (
        ')]}\' [["Delta Bakery 1 King St, Toronto",['
        '["0x1:0x2","Delta Bakery",null,["Bakery"],"Toronto",'
        '"Delta Bakery, 1 King St, Toronto, ON M5V 1A1, Canada",'
        '"tel:+14165550199",null,null,"https://unrelated-optics.com/"]]]'
    )
    shell = (
        '<html><head><link href="/search?tbm=map&q=delta&amp;hl=en"></head></html>'
    )
    unrelated = (
        "https://unrelated-optics.com/",
        """<html><head><title>Global Optics</title></head><body>
        <p>Riflescopes and night vision equipment.</p>
        <a href="mailto:sales@unrelated-optics.com">Sales</a>
        <a href="tel:+14165550111">Call</a>
        <a href="https://www.facebook.com/globalscopes">Facebook</a>
        </body></html>""",
    )

    def fetch(url, **kwargs):
        if "tbm=map" in url:
            return url, raw_maps
        if "google.com/maps/search" in url:
            return url, shell
        if "unrelated-optics.com" in url:
            return unrelated
        raise AssertionError(f"Unexpected fetch: {url}")

    contacts = find_contacts(
        "Delta Bakery",
        address="1 King St, Toronto, ON M5V 1A1",
        city="Toronto",
        niche="bakeries",
        fetch=fetch,
        use_search=False,
    )
    assert any("416" in phone for phone in contacts.phones)
    assert contacts.address.startswith("1 King St")
    assert "sales@unrelated-optics.com" not in contacts.emails
    assert contacts.socials == {}
    assert contacts.websites == ()


def test_google_maps_lookup_reads_public_listing_fields():
    raw_maps = (
        ')]}\' [["Maple Bakery 123 Maple St, Toronto",['
        '["0x1:0x2","Maple Bakery",null,["Bakery"],"Toronto",'
        '"Maple Bakery, 123 Maple St, Toronto, ON M5V 1A1, Canada",'
        '"tel:+14165550100",null,null,"https://maplebakery.ca/",'
        '"https://www.facebook.com/maplebakery"]]]'
    )
    shell = (
        '<html><head><link href="/search?tbm=map&q=maple&amp;hl=en"></head></html>'
    )

    def fetch(url, **kwargs):
        if "tbm=map" in url:
            return url, raw_maps
        if "google.com/maps/search" in url:
            return url, shell
        raise AssertionError(f"Unexpected fetch: {url}")

    maps = google_maps_lookup(
        "Maple Bakery",
        address="123 Maple St, Toronto, ON M5V 1A1",
        city="Toronto",
        fetch=fetch,
    )
    assert any("416" in phone for phone in maps.phones)
    assert "https://maplebakery.ca/" in maps.websites
    assert maps.address == "123 Maple St, Toronto, ON M5V 1A1, Canada"
    assert maps.socials.get("facebook") == "https://www.facebook.com/maplebakery"


def test_find_contacts_ignores_unrelated_search_junk():
    def fake_search(query):
        return (
            "bing",
            [
                {
                    "url": "https://amadeus.com/en",
                    "title": "Amadeus Travel Technology",
                    "snippet": "Book flights and manage travel worldwide.",
                },
                {
                    "url": "https://en.wikipedia.org/wiki/Amadeus_(film)",
                    "title": "Amadeus (film) - Wikipedia",
                    "snippet": "A 1984 film directed by Milos Forman.",
                },
            ],
        )

    def fetch(url, **kwargs):
        raise AssertionError(f"Unrelated search result should not be fetched: {url}")

    contacts = find_contacts(
        "Amadeus",
        address="Cumberland Street, Toronto",
        city="Toronto",
        niche="bakeries",
        fetch=fetch,
        search=fake_search,
        use_maps=False,
    )
    assert contacts.emails == ()
    assert contacts.sources == ()
