"""Check directly transcribed scalar measurements against real cited wording."""
from decimal import Decimal, InvalidOperation
import re
import unicodedata

NUM = r"[+-]?(?:\d+(?:,\d+)*(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+|\s*[×x]\s*10\s*\^?\s*[+-]?\d+)?"
TOKEN = re.compile(r"(?<![A-Za-z0-9_.])("+NUM+r")(?![A-Za-z0-9_.,]\d)")
UNITS = ('kPa','MPa','Pa','pA','mA','A','mV','V','ns','μs','ms','min','s','h',
         'μm','mm','cm','nm','km','m','mg','kg','g','mL','μL','L','kHz','MHz','Hz','°C','K','%','dB')
UNIT = re.compile(r"\s*("+"|".join(map(re.escape,sorted(UNITS,key=len,reverse=True)))+r")(?![a-zA-Zμ/])")
def normal(text):
    return unicodedata.normalize('NFKC',str(text or '')).replace('−','-')
def key(token):
    token=re.sub(r"\s*[×x]\s*10\s*\^?\s*","e",token)
    if ',' in token:
        # The source may use a decimal comma or a thousands separator. Preserve the spelling.
        return token.lstrip('+')
    try:return Decimal(token)
    except InvalidOperation:return token

def scalar_issue(value,unit,quote):
    """None for a supported scalar or a non-scalar requiring editorial interpretation."""
    text=normal(value).strip()
    u=normal(unit).strip()
    if u and text.endswith(u):text=text[:-len(u)].strip()
    m=re.fullmatch(r"\s*("+NUM+r")\s*",text)
    if not m:return None
    source=normal(quote)
    target=key(m.group(1))
    hits=[m for m in TOKEN.finditer(source) if key(m.group(1))==target]
    if not hits:
        return f"The quoted passage does not contain the signed value {value!r}. Cite its exact observation."
    if u in UNITS:
        measured=[]
        for hit in hits:
            attached=UNIT.match(source[hit.end():])
            measured.append(attached.group(1) if attached else None)
        if all(s is not None and s!=u for s in measured):
            return f"The quoted value uses {', '.join(dict.fromkeys(measured))}; the cell specifies {u}."
    return None
