# FoodData Central fixtures (C8 Meal Planner)

Recorded from the public FoodData Central API (https://fdc.nal.usda.gov/api-guide) on
2026-10-08 with the api.data.gov demo key. FDC data is public domain (CC0 1.0). No key is
stored here. Tests and `flask seed` read these files; nothing is fetched in tests.

| File | What it is |
|---|---|
| `sr_legacy_foods.json` | 33 SR Legacy foods in FDC's full format, the shape `POST /v1/foods` returns. Trimmed to keep file size down: each food keeps `fdcId`, `description`, `dataType`, `publicationDate`, `ndbNumber`, `foodClass`, `foodCategory`, every `foodPortions` entry, and the `foodNutrients` entries (verbatim) for the seven tracked nutrients: 208 energy kcal, 203 protein, 204 fat, 205 carbohydrate, 291 fiber, 269 sugars, 307 sodium. Chia seeds (170554) have no sugars entry in FDC. |
| `food_171583_full.json` | One untrimmed `GET /v1/food/171583` answer (vegetable broth), used by the live connector test through a fake transport. |
| `search_lentils_abridged.json` | One `GET /v1/foods/search` result (lentils, 172420) in FDC's abridged format (`nutrientNumber` and `value`), trimmed to the tracked nutrients. It has no portions. |
| `kitchen_staples.json` | Four SR Legacy foods recorded on 2026-12-23 for kitchen seed: tap water (173647), table salt (173468), baker's yeast (175043) and honey (169640). Tracked nutrients plus potassium, calcium, iron, magnesium, vitamin C and saturated fat when FDC lists them. |

## Hand-checked test recipes

Grams x FDC amount per 100 g / 100, summed. Values straight from the fixture (per 100 g):
lentils 172420 352 kcal; onion 170000 40; vegetable broth 171583 5; cumin 170923 375;
oats 173904 379; whole milk 171265 61; chia 170554 486; banana 173944 89;
french or sourdough bread 172675 272; salted butter 173410 717.

| Recipe (servings) | Ingredients in grams (how the amount was entered) | Energy total | Per serving |
|---|---|---|---|
| Test lentil soup (4) | lentils 384 (2 cup, FDC cup 192 g), onion 110 (1 medium), broth 884 (4 cup, FDC cup 221 g), cumin 2.1 (1 tsp, FDC "tsp, whole" 2.1 g) | 1351.68 + 44.0 + 44.2 + 7.875 = **1447.755 kcal** | **361.93875 kcal** |
| Test overnight oats (2) | oats 81 (1 cup), milk 244 (1 cup), chia 28.349523125 (1 oz, exact), banana 118 (1 medium) | 306.99 + 148.84 + 137.7787 + 105.02 = **698.6287 kcal** | **349.3143 kcal** |
| Test sourdough toast (1) | bread 60 (grams), butter 14.2 (1 tbsp, FDC tbsp 14.2 g) | 163.2 + 101.814 = **265.014 kcal** | **265.014 kcal** |

Lentil soup protein: 3.84 x 24.63 + 1.10 x 1.1 + 8.84 x 0.24 + 0.021 x 17.81 = **98.28481 g**.
Overnight oats sugars: 27.5553 g from oats, milk and banana; chia has no FDC sugars value, so it
is reported as missing, not counted as zero.
