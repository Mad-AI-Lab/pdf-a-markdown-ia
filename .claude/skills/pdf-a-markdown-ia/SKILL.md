---
name: pdf-a-markdown-ia
description: "Converts any PDF (digital, scanned or mixed) into page-split Markdown to work with any AI (Claude, ChatGPT, Gemini, Copilot, local models) using as few tokens as possible. Saves images, wiring diagrams, schematics and tables apart in the lightest format (lossless WebP for diagrams, lossy only for photos), cross-referenced to their text and position. Runs free local OCR with Tesseract on scanned pages and text inside images. Also answers questions about already converted documents. Triggers: 'convert this PDF to markdown', 'scanned PDF to md', 'prepare this leaflet for ChatGPT/Gemini/Claude', 'extract diagrams and tables from the PDF', 'OCR this PDF', 'installation manual to markdown', 'use this PDF with AI without wasting tokens', 'process the PDFs in input', 'convierte este PDF', 'pasa el manual a markdown', or any question about a document already converted in output/."
---

# PDF to Markdown for any AI

Converts a PDF into a lightweight index and one `.md` file per PDF page. Figures, diagrams and tables are saved apart, in the smallest format that keeps detail, and stay linked to the text and position where they were. Works locally and for free: the PDF is never sent to any service.

Always reply in the user's language. Output files and labels are in Spanish; their meaning is given in brackets below.

**Golden rule: the PDF's native text is untouchable. It is never rewritten, summarised, translated, corrected or reordered. OCR output is a machine reading, not original text: it is always tagged `⟨ocr N %⟩` and never presented as verbatim.**

All commands run from the **kit root** (the folder containing `scripts/`, `input/` and `output/`).

---

## Step 1. Find the PDF

1. If the user gives a path, use it.
2. Otherwise, look for `input/*.pdf`.
3. If there are no PDFs, say: *"Copy the PDF into the `input/` folder (or tell me its path) and I'll convert it."*
4. If they want the output elsewhere, use `--out "<folder>"`. A subfolder named after the original PDF is created.

OCR languages: `spa+eng` by default. If the PDF is clearly in another language, add it, e.g. `--idiomas spa+eng+fra`. Common codes: `spa`, `eng`, `fra`, `deu`, `ita`, `por`, `cat`, `nld`.

---

## Step 2. Convert

Tell the user: *"Converting… The first time I install what's needed (all free)."* A manual with hundreds of pages takes a few minutes.

```bash
python scripts/pdf_to_md.py input/                                  # every PDF in input/
python scripts/pdf_to_md.py "input/manual.pdf" --idiomas spa+eng+fra
python scripts/pdf_to_md.py "input/manual.pdf" --out "D:/destination"
```

| Option | Effect |
|---|---|
| `--ocr auto` (default) | OCR on scanned pages, text inside images and tables with drawn text |
| `--ocr todo` | Also OCR on vector drawings that already contain text |
| `--ocr no` | No OCR (faster) |
| `--dpi 200` | Sharper figures. Vector diagrams are always rendered at 200 minimum |
| `--completo` | Adds `documento-completo.md` (full document). Only if the user asks |
| `--motor libre` (default) | pdfplumber (MIT) + pypdfium2 (Apache/BSD). Permissive licences, fine for commercial use |
| `--motor pymupdf` | Alternative engine with PyMuPDF (**AGPL-3.0**). Optional, for comparison |

Compare both engines: `python scripts/comparar_motores.py "<folder with PDFs>"` (needs `pymupdf` and `psutil`).

Optional: with `opendataloader-pdf==2.7.0` (Apache-2.0) and Java 11+ (PATH or `JAVA_HOME`), the `libre` engine takes paragraph and heading boundaries from OpenDataLoader. Java is stopped after 60 s (`PDF_MD_ODL_TIMEOUT`). Without them, or with `PDF_MD_ODL=0`, it uses its own rules. `_validacion.md` says which one was used. If it says a piece is missing, show the user the command it prints.

### Dependencies (all free, no sign-up)
- **The scripts never install anything by themselves.** If something is missing they stop (or warn) and print the exact command. Show that command to the user and let them run it (or approve it): do not install packages or programs on your own.
- **pdfplumber, pypdfium2 and Pillow:** tested versions pinned in `requirements.txt` (`python -m pip install -r requirements.txt`). Python 3.11+.
- **Tesseract OCR:** only for scanned pages or text inside images. If it is missing, the conversion **still runs** and warns with the command: Windows `winget install -e --id UB-Mannheim.TesseractOCR` · macOS `brew install tesseract` · Linux: the `tesseract-ocr` package from the system package manager (needs administrator rights).
- **OCR languages:** downloaded from a fixed version of the official `tesseract-ocr/tessdata_fast` repository into `tessdata/`, and kept only if their SHA-256 fingerprint matches (23 languages listed in the script). Other languages are never downloaded automatically: the warning says where to get them.

**Never use or suggest paid or sign-up services:** cloud OCR, AI APIs or online converters.

If it fails:
- `python` does not exist → retry with `py`, then `python3`. On Windows, `scripts\ejecutar-python.cmd scripts/pdf_to_md.py input/` tries all three. If none exists, explain how to install Python from python.org ticking «Add python.exe to PATH».
- «… se ha instalado, pero este Python no lo ve todavía» (installed, but this Python can't see it yet) → run the same command again.
- Password-protected PDF → ask for an unprotected copy.

---

## Step 3. Validate (mandatory)

1. Read `output/<doc>/_validacion.md`.
2. **Coverage must be 100 % with 0 broken references.** Coverage is measured against what is actually written in `pages/` and `tables/`. Headers, footers and page numbers are left out on purpose and do not count, so **any word listed under «Palabras no localizadas» (words not found) is really missing**. For each listed page, open it in the PDF and copy what is missing verbatim into its place in `pages/pNNN.md` (or `tables/…md` if it is a cell). Change nothing else. Then tell the user which pages and what was missing.
3. **Duplicated words: must be 0.** If there are any, open the page: it is usually text that appears both as a paragraph and inside a table. Keep each text once, where it sits in the PDF.
   **Adjacent words split apart:** compare the table with the PDF. If the script split something that belongs together (a value and its unit, a code and its meaning), join it in the right cell. If it is a real table column, leave it. Critical in wiring diagrams and technical tables.
   **«Texto desordenado» (text out of order): must be 0.** Each listed pair is the end of a line and the start of the line right below it in the same PDF column, which are no longer together in the output; «lista numerada fuera de orden» (numbered list out of order) shows the item numbers as written (e.g. `1, 4, 2, 5, 3`: a two-column legend that got interleaved). Open the page in the PDF and move the lines back into the PDF's order. Only reorder: never change, add or remove a word. Tell the user which pages you fixed. The script already tries the PDF's own text order on pages where the column cut mixes the text and keeps whichever leaves less disorder (pages listed under «Orden de lectura tomado del PDF»); whatever is still listed has to be fixed by hand.
   **Automatic review (since v1.7.3):** the script checks every page before saving it. Without changing any word, it joins sentences cut into two paragraphs and loose fragments that close a sentence. What it cannot fix safely is listed in the «Revisor automático» section of `_validacion.md` (and in `manifest.json` → `review`): `aviso_en_dibujo` (a written notice that is only in a figure's labels), `titulo_raro` (heading that starts with a bullet or lowercase, or ends with a comma), `simbolo_roto` and `trozos_sueltos`. Open each listed page in the PDF and fix it by hand like disordered text: only join or reorder, never change words.
4. **Safety notices (if `INDICE.md` has an «Avisos de seguridad» section).** These are boxes whose level (danger, warning, caution…) is shown only by the colour of their icon. In the pages they sit between `*⚠ pNNN-aN · aviso de color <colour> …*` and `*⚠ fin pNNN-aN*`. If the PDF has its own legend (a box starting with "Danger", "Warning"…), the script already uses it and says so: «leyenda del PDF, pN». If a colour says «sin confirmar» (unconfirmed), look for the legend in the PDF (usually near the start: "symbols used in this manual") and the example icon `images/aviso-<colour>.*`, then write the meaning in the INDICE table, in each `"meaning"` under `callouts` in `manifest.json` and in `avisos.md`. If the PDF has no legend, leave the conventional meaning marked as such.
5. **Graphic symbols (if `INDICE.md` has a «Símbolos gráficos» section).** `⟦x⟧` is a glyph from a pictogram font, not the letter x. Open each `images/glifo-*` image and replace «(sin describir)» (not described) in the INDICE table with what you see: the equivalent character and its name (`≥ greater than or equal`, `● filled dot`). Put the same in `"meaning"` under `symbols` in `manifest.json`. Do not touch the page text. If it cannot be made out, write «(no se distingue)» (cannot be made out).
6. **OCR section:** below 80 % confidence, warn that the page has unreliable readings and show the «lecturas dudosas» (doubtful readings).
7. **«tabla con texto en trazos vectoriales» warnings** (table with text drawn as vector strokes): cells filled by OCR are tagged `⟨ocr⟩`. If cells remain empty or doubtful, offer to review them by reading the table image and tag corrections `⟨img⟩value`.
8. **«OCR no disponible»** (OCR not available): explain which pages stayed as images only and give the install command.
9. Spot-check: open a diagram figure and check the crop includes the whole diagram and its dimensions.

---

## Step 4. Describe figures (optional, recommended for diagrams and assembly drawings)

Ask: *"Do you want me to describe the figures? I do it once, and afterwards no AI needs to open the images, which saves a lot of tokens."*

If they accept, for each figure (`manifest.json` → `items` of type `figure` without `"repeated": true`):
1. Open it.
2. Write 1 or 2 factual lines. In wiring diagrams: terminals, wire colours, connections and visible symbols. Example: *"3-pole terminal block D: L (brown) to terminal 1, N (blue) to terminal 2, PE (green-yellow) to terminal 3; supply 230 V~ 50 Hz."*
3. Append ` · desc: …` to the italic line under the image in `pages/pNNN.md`, and the same in the manifest's `"description"`.
4. Only what is visible. If something is ambiguous, «(no se distingue)». Never infer connections, measurements or steps that are not drawn or written.

---

## Step 5. Present the result

- Output path, number of pages, figures and tables, and total image size.
- Estimated total tokens and the heaviest page.
- Coverage, OCR summary (pages, average confidence) and warnings.
- Safety notices found, by colour and meaning, and any text-order fixes you made.
- How to use it with each AI: see `LEEME-IA.md`.

Offer: describe figures, higher resolution, another OCR language or convert another PDF.

---

## Query mode (already converted document)

1. Read **only** `output/<doc>/INDICE.md`. Its *Contenido* (contents) gives each chapter's page range (`→ p71–79`).
2. If the chapter makes the area clear, read only those `pages/pNNN.md`.
3. Otherwise, grep `output/<doc>/pages/`:
   - **Rank pages with matches in native text first, then pages that only match in `⟨ocr` lines** (readings from screenshots, rating plates, photos, drawn tables). Do not discard them: sometimes the answer is only there.
   - With many matches, narrow down with more specific terms.
4. `paginas.md` (one line per page) only if the index and search are not enough.
5. Open an image only if the answer depends on it and it has no `desc`.
6. Cite the page and id: *"Connection diagram (p2, figure p002-f1)"*. If the page starts with *Cabecera/pie: …* (header/footer), that line tells which section it belongs to.
7. If the answer relies on `⟨ocr⟩` text, say so and give the confidence.
8. `⟦x⟧` is a graphic symbol, not a letter: translate it with the «Símbolos gráficos» table in INDICE.md (`cos ϕ ⟦u⟧ 0,8` → `cos ϕ ≥ 0,8`).
9. Text between `*⚠ pNNN-aN · aviso de color …*` and `*⚠ fin pNNN-aN*` is a safety notice. When you quote it, always give its level (the «Avisos de seguridad» table in INDICE.md, or the `→ Danger` already on the marker). For "all the safety warnings", read `avisos.md` instead of every page.
10. Avoid `manifest.json` and `documento-completo.md`: they are the most expensive.
11. If something is not in the document, say so. Never invent, especially in wiring diagrams, measurements or safety warnings.
