# Supplier Stock Import

How the vendor's stock report becomes products, brands and photos without
touching the live catalogue until an admin has reviewed it.

## The input

The vendor sends a single stock-report workbook (`stockk.xlsx`). It has no
template columns, no brand column and no photo column:

| No | Item Code | Item Name | Quantity | SRate |
|----|-----------|-----------|----------|-------|
| 1 | `20234` | `LIVER TYPE GREASE GUN 20234` | 3 | 387 |
| 2 | `2214752` | `SPIRAL BEVEL GEAR 10 FOR M9506B 2214752` | 6 | 84 |
| 3 | `  GENERATOR 3 KV  ` | ` GENERATOR 3KV ` | 1 | 0 |

Observations from the real file (29-Nov-2026 report):

- 17,662 spreadsheet rows after the title block; 17,496 valid item lines.
- 14,007 distinct products after grouping; 3,489 duplicate lines merged.
- 925 products end with negative stock (returns/adjustments) and are clamped to 0.
- 297 products have no price and are imported **inactive**.
- Item names are ALL CAPS free text. Brands are embedded in the name
  (`TAPARIA DRILL BIT`, `ARMATURE FOR GRINDER KENYU`), and many rows are generic
  spare parts with no brand at all.
- The item-code column sometimes contains a description instead of a code
  (`GENERATOR 3 KV`), so identity needs a name fallback.
- The same code can appear several times with different rates (batch/location
  differences) and must be merged.

## Why the old bulk importer is not enough

`product/excel/import_engine.py` expects a clean template with `name` and
`brand` columns and writes products row-by-row immediately. That works for a
prepared catalogue, but it cannot handle this file:

- no brand column;
- duplicate codes;
- descriptions in the code column;
- title/footer rows;
- no review step, so one bad inference becomes live data;
- no photo-pack workflow.

The new flow keeps the existing template importer for prepared files and adds a
dedicated **staged supplier import** for the vendor's raw report.

## Pipeline

```
report.xlsx ──► parse ──► group ──► brand match ──► stage rows
                                                      │
                                              review in admin
                                          (map brands, fix rows)
                                                      │
photo.zip ────────────────────────────────────► match ─┤
                                                      ▼
                                              commit (Celery)
                                                      │
                                         Product + ProductPrice
                                         + ProductImage (originals)
                                                      │
                                          resize variants (Celery)
```

### 1. Parse

`product/imports/supplier_stock.py`

- Finds the header row by name (`Item Code`, `Item Name`, `Quantity`, `SRate`),
  so the title block, report date and footer are ignored.
- Accepts `.xlsx`, `.xlsm` and `.csv`.
- Ignores separator rows (`------`), total rows and the `Created …` footer.
- Parses numbers with commas and currency symbols.
- Rejects codes that are really descriptions (spaces + long, or same as name)
  and falls back to name-based identity.

### 2. Group / de-duplicate

Rows are grouped by:

- `code:<normalised item code>` when the code is usable;
- `name:<normalised item name>` otherwise.

Within a group:

- quantity is summed;
- the most common positive rate wins (ties go to the higher rate);
- the most common item name wins;
- rate variance, merged-row count and negative stock are recorded as issues.

This produces one staged row per real product, not one per spreadsheet line.

### 3. Brand matching

`product/imports/brands.py`

- A curated catalogue of known tool/hardware brands and aliases is matched on
  **whole tokens**, preferring a match at the start of the name.
- `ACE` does not match inside `FACE`; `KENYU` matches inside
  `ARMATURE FOR GRINDER KENYU`.
- Brands that are also ordinary words (`TOTAL`, `ULTRA`, `GLOBAL`, `ACE`,
  `BULL`, `IDEAL`, `LULU`) get lower confidence when matched mid-name and are
  surfaced in the review list.
- Rows with no match keep their first token as a **candidate prefix**
  (`MAL`, `VELMOC`, `KHAITHAN`, …).
- Generic product nouns (`ARMATURE`, `SWITCH`, `BEARING`, `SCREW`, …) are
  filtered out of the review list so it shows brand-looking prefixes, not a
  wall of spare-part nouns.

When an admin maps a prefix in the UI, the mapping is stored as a
`BrandAlias`. The next import matches it automatically.

Unmatched products are committed under a real `Generic` brand. They remain
visible and can be reassigned later; nothing is silently dropped.

### 4. Photo pack

`product/imports/images.py`

Photos are uploaded as one ZIP. The contract is **filename = item code**:

```
20234.jpg
2214752.png
0626T.jpg          # matches item code 0626/T
698VVC2-2.jpg      # second photo for 698VVC2
nested/folder/OK.jpg
```

Matching is case/punctuation-insensitive and falls back to the full item name.
Supported: jpg, jpeg, png, webp, gif, bmp, tif, tiff. Multi-photo suffixes are
`-1`, `_2`, `(3)`. Unmatched files are reported on the job.

Photos can be uploaded before or after the commit. After commit, matched
photos are attached to the existing products immediately. Originals are saved
and the existing LOW/MID/HIGH resize task is queued in batches of 200 products.

### 5. Commit

`product/imports/commit.py`

- Runs in Celery (`commit_catalog_import`), with progress updates every 100
  products.
- Matches existing products by `Product.catalog_key`, then `supplier_code`,
  then (for manually-created products only) name + brand.
- Sets stock, supplier code, model number, brand and price.
- Prices: `mrp = selling_price = SRate`, discount 0. The store treats prices as
  GST-inclusive.
- Zero/negative prices are imported **inactive**, never published at ₹0.
- Negative stock is clamped to 0.
- Is idempotent: re-running the same file updates the same products instead of
  creating duplicates.
- Per-row savepoints mean one bad row does not abort the entire import.

## Data model

`CatalogImportJob`

- file, image ZIP, status, counts, brand summary, unmatched brands/images,
  errors, progress, timestamps.

`CatalogImportRow`

- one grouped product: raw code/name, quantity, rate range, brand FK,
  brand candidate/confidence/source, issues, matched image names, committed
  product, status (`ready`, `unbranded`, `no_price`, `ignored`, `error`).

`Product` additions

- `supplier_code` — vendor item code (not necessarily a valid SKU).
- `catalog_key` — stable import identity (`code:…` / `name:…`), unique.

`BrandAlias`

- alternative brand spelling (`STHIL` → Stihl), unique normalized alias.

## API

All write endpoints require the staff **admin** role.

```
GET/POST /product/catalog-imports/
GET      /product/catalog-imports/<id>/
GET      /product/catalog-imports/<id>/rows/?status=&unbranded=&search=&page=
PATCH    /product/catalog-imports/<id>/rows/<row_id>/
POST     /product/catalog-imports/<id>/map-brand/
POST     /product/catalog-imports/<id>/images/
POST     /product/catalog-imports/<id>/commit/
```

## Admin UI

`/admin/stock-import`

1. Upload the report (optionally with the photo ZIP).
2. Review counts and parsed brands.
3. Map unknown brand prefixes; fix individual rows inline.
4. Upload/replace the photo ZIP and see matched counts.
5. Commit and watch progress.

## Operational notes

- 14k products commit in roughly one minute on the dev database (≈3 ms/row).
- The commit task is idempotent; if the worker dies, re-run the commit.
- Nginx body limit is raised to 1 GB for photo ZIPs; the API rejects reports
  over 100 MB and image ZIPs over 1 GB.
- Brand mappings and photo matching are stored on the job, so an admin can
  pause and resume review across sessions.

## Known limits / next steps

- Brand extraction is dictionary-based; genuinely new brands need one manual
  mapping (then they are automatic). This is intentional: parsing the first
  word unconditionally would create brands called `ARMATURE`.
- Categories are not inferred from the report yet. Keyword rules can be added
  after the first catalogue is live.
- The report carries no HSN/GST/weight/dimensions. Defaults apply until the
  catalogue team fills them in.
- Names are kept as the vendor wrote them (uppercase). A display-name
  normaliser can be added if the storefront needs sentence case.
- The vendor's `SRate` is treated as the selling price. If it is actually a
  purchase rate, add a margin rule before commit.
- Products that disappear from a later report are not auto-deactivated; the
  import only creates/updates rows present in the file. Add a snapshot policy
  if the vendor report is the source of truth for delisting.
