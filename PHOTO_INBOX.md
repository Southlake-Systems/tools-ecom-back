# Photo Inbox

How to add photos for thousands of products without renaming files.

## Why not "name every photo by item code"

Renaming 1,000+ files is error-prone and impossible for brochure images that
were never separate files. The Photo Inbox makes the filename a *hint*, not a
requirement:

- Upload phone photos as-is (`IMG_4821.jpg` is fine).
- Upload a ZIP of folders (folder names are used as hints too).
- Upload a brand brochure PDF; the system extracts product images and reads
  the page text to suggest products.

Nothing is attached to a product until a staff member accepts a suggestion or
assigns the photo.

## Workflow

```
photos / ZIP ─┐
              ├─► Photo Inbox ─► suggestions ─► accept / bulk assign ─► ProductImage
brochure PDF ─┘
```

### 1. Import the catalogue first

Commit the supplier stock report in **Admin → Stock Import**. The Photo Inbox
suggests products from the catalogue; if you upload photos before committing,
use **Re-match** after the catalogue exists.

### 2. Add photos

**Phone photos / ZIP**

- Select any number of images, or one ZIP.
- Filenames can be anything. If a filename contains an item code (`IMG_20234.jpg`)
  or the exact item name, that product is suggested.
- Folder names are used as a fallback: `20234/IMG_1.jpg`, `20234/IMG_2.jpg`
  both suggest item `20234`. This is the fastest way to batch phone photos:
  make one folder per product code, drop 2–5 photos in it, ZIP the parent.
- If the photos are actually photos of brochure pages, tick **Try OCR**. The
  first 40 images per upload are OCR'd and the recognised text is used to
  suggest products.

**Brand brochure PDF**

- Upload the PDF as received.
- Every page is stored as a **Brochure page**.
- Embedded product images are extracted as **Product images** (tiny images,
  logos repeated across the brochure, and extreme aspect ratios are skipped).
- The page text layer is used to suggest products. Text within ~70 pt of each
  image is used as its caption, which is more accurate than the whole page.
  The match is restricted to brands mentioned on the page.
- Scanned brochures with no text layer are OCR'd (first 15 pages).

### 3. Review and assign

- **Suggested** photos show the top two product matches with a confidence score
  and the reason (`exact item code`, `3/4 name words`, `brand on page`).
- Click a suggestion to attach that photo.
- Or select many photos and use the bulk bar:
  - search a product by name/code and **Assign**;
  - **Accept suggestions** for the selected photos;
  - **Ignore** or **Delete**.
- **Accept all 90%+ suggestions** assigns every high-confidence match in one
  click (500 at a time).
- **Re-match** re-runs suggestions after a catalogue import or brand update.

### 4. After assignment

The photo is copied into the product gallery as a `ProductImage`, becomes the
thumbnail if the product had none, and the existing LOW/MID/HIGH resize task is
queued. Removing the assignment deletes that gallery image.

## What counts as a good product photo

- At least **600×600 px**; square or 4:3 works best.
- Product centred, plain/white background where possible.
- One product per image. Brochure pages with several products should use the
  extracted product images, not the full page.
- JPG, PNG, WEBP; max 30 MB per image.

## A realistic rollout plan

You do **not** need 14,000 photos on day one.

1. **Week 1 — catalogue live with brand/category placeholders.** Import all
   items and prices. Products without photos still sell; add a brand logo or
   category placeholder as the fallback image.
2. **Week 2 — top 300–500 SKUs.** Photograph the fast movers, or pull their
   images from the brand brochures. This covers most of the revenue.
3. **Week 3+ — brochure batches.** One brand brochure at a time. Upload,
   accept high-confidence matches, bulk-assign the rest by page/brand.
4. **Ongoing — new stock.** Phone photo → Photo Inbox → assign, or drop it in a
   folder named with the item code.

## API

```
GET  /product/photo-inbox/?status=inbox|suggested|unassigned|assigned|ignored
POST /product/photo-inbox/upload/          # files[] or file=zip, ocr=true
POST /product/photo-inbox/brochures/       # file=pdf
POST /product/photo-inbox/assign/          # asset_ids[], product_id
POST /product/photo-inbox/accept/          # asset_ids[], min_score
POST /product/photo-inbox/resuggest/       # asset_ids[]
POST /product/photo-inbox/ignore/          # asset_ids[]
POST /product/photo-inbox/unassign/        # asset_id
POST /product/photo-inbox/delete/          # asset_ids[]
GET  /product/photo-inbox/products/?q=...  # product search
```

## Limits / notes

- Brochure extraction keeps the first 150 pages per PDF; split larger
  catalogues.
- OCR is best-effort and needs `tesseract` in the runtime image. The Docker
  image installs `tesseract-ocr` for this reason.
- Logo/repeated-image filtering is heuristic. Repeated images appearing on more
  than 20% of pages are skipped.
- Page renders are stored for context and can be assigned, but extracted
  product images are almost always the better choice.
- The inbox does not crop images yet. Crop page scans before upload if a page
  contains several products and no separate images were embedded.
