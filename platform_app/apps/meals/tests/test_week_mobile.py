"""The week grid and the shopping list stay on the meals home page."""


def test_home_has_week_grid_and_shopping_list(client, login, viewer):
    login(viewer)
    html = client.get("/meals/").get_data(as_text=True)
    assert 'class="data week-grid"' in html
    assert 'data-shopping-list' in html and "Shopping list" in html
    assert 'class="meal-label"' in html
