# Correcting diagram arrows within an authorized edit region

## Good task

A figure editor may need to reverse one arrow while the box positions, intermediate bends, adjacent arrows and labels must remain fixed. A separate request may authorize a complete layout change. The inputs are the source image, correct directed relationships, layout and edit scope. The outputs are the revised image, its change record and the requested result manifest. The supplied relationship list defines the science.

## Good work

SKILL.md distinguishes local correction from authorized reflow. For a restricted correction, prepare the source coordinates, permitted terminal regions and locked areas. scripts/local_arrows.py builds a mask and guide from the existing connector's terminal segments, checks source and target attachment, and compares arrowhead, flat bar and plain-line signatures. Use the authorized image editor with the original and mask, retain the actual returned image, then composite and inspect the permitted pixels. If the terminal touches protected material, leave the edge unresolved. For complete reflow, scripts/g02.py plans and renders node and relation geometry. scripts/check_reflow.py checks an aligned returned image against those routes.

## Observed effects and limits

On an original 720 × 360 optical-bench diagram with a reversed elbow arrow, the earlier workflow corrected the direction but produced an 847 × 470 canvas. The scoped deterministic repair changed 256 pixels on the original canvas. No pixels changed outside its mask or inside protected regions. When a protected rectangle blocked the required target arrowhead, the tool left the image unchanged and reported the conflict. These observations cover the deterministic guide and scope check. The earlier full-layout entry scored 80/100 in the official evaluation, which did not identify a specific defect.


An actual image editor then received the source and the geometry guide. It returned a larger raster. After registration at five separated landmarks the revised tool found a plain line at the source, a directed head at the destination, and 456 changed pixels. None of those changes reached a protected area or fell outside the allowed terminal masks. The example covers a single elbow connector with a flat local background. Registration may fail on a deformed response or a textured diagram.
