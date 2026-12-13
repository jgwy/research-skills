# Local image-model handoff

Required: Python 3, Pillow, NumPy, fontTools, and a font installation available to Fontconfig. Tesseract and installed OCR language packs enable independent pixel readback. The DSH runtime supplies the image editing tool. The offline utilities do not transmit files or store credentials.

A plan is JSON. Use one item per authorized label, for example:

    {
      "case_id": "example",
      "source": "source.png",
      "language": "English",
      "protected_boxes": [[10, 70, 210, 75]],
      "labels": [{
        "id": "axis-a", "old_text":"Threshold: 5 mm",
        "text":"Threshold: 4 mm", "lines":["Threshold: 4 mm"],
        "authorized_box":[15,18,208,65], "erase_box":[24,29,169,54],
        "text_box":[19,21,201,62], "latin_font":"latin_sans",
        "cjk_font":"cjk_sans", "size_px":18, "min_size_px":16, "align":"left"
      }]
    }

All rectangles are native pixels in left, top, right, bottom order. Right and bottom edges are exclusive. Set the larger authorized_box from the permitted scope, rather than expanding it to count pixels the finished text happened to touch. erase_box covers the old ink; text_box can be a different part of the authorized area. protected_mask is an optional full-size grayscale raster with nonzero pixels protected. A label can also supply a full-size safe_mask whose nonzero pixels are editable. For deletion use empty text and an empty lines list. A missing glossary entry stays unchanged and is recorded as awaiting confirmation. The output figure defaults to figure.png; choose another lossless PNG filename through figure when required. result_fields can supply additional case-specific fields and measured values.

Use g04.py fonts to inspect the available families. Specify font roles or a locally installed font path with the desired collection index. Typesetting resolves individual Latin, CJK and mathematical glyph runs; preserve the stored text exactly where punctuation or scientific notation matters. The renderer reports missing coverage or inability to fit within the designated box.

**Runtime sequence.** Prepare the mask and English editing prompt. Supply them and the original raster to the image editor actually listed in your environment. Retain its original returned raster. For an editor that uses a different resolution, supply registration_landmarks with at least two separated, distinctive boxes on unaffected objects in source coordinates. Run the compose command with its genuine tool name. The mask isolates the unwanted inscription. Local composition then uses only the allowed portion of that returned plate, adds the exact glyphs, and retains the original layer elsewhere. Keep the mask, returned plate, plan and label record for reproduction. The optional registration check accepts an aspect discrepancy no larger than one percent, with at least 0.57 grayscale correlation per landmark and at most two pixels of residual translation after resampling. These checks suit a level background around the lettering. Use dense local landmarks and inspect a non-uniform background before accepting the result. Source-dependent background detail hidden underneath the original letters may remain uncertain after inpainting and warrants visual review.
