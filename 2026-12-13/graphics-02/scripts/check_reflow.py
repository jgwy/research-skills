"""Check a real returned image against its registered directed reflow plan."""
import argparse
import json
from pathlib import Path
from PIL import Image
from g02 import verify

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("plan","routes","image","report"):
        parser.add_argument(arg,type=Path)
    args = parser.parse_args()
    plan, routes = [json.loads(p.read_text()) for p in (args.plan,args.routes)]
    with Image.open(args.image) as image:
        if list(image.size) != plan["size"]:
            parser.error("Register the actual returned geometry before checking its endpoints")
    result = verify(plan,args.image,routes)
    result["inspected_file"] = args.image.name
    args.report.write_text(json.dumps(result,indent=2))
