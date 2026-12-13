"""Bind substitution values to signed tokens in the named source paragraphs."""
import math
import re
import unicodedata

import fxlib as fx


NUMBER = re.compile(
    r'(?<![A-Za-z0-9_.+\-])[-+]?\s*(?:\d{1,3}(?:,\d{3})+|\d+|\.\d+)'
    r'(?:\.\d+)?(?:\s*[×x*]\s*10\^?\(?[-+]?\d+\)?|[eE][-+]?\d+)?'
)
UNIT = re.compile(r'\s*([A-Za-zμµΩÅ%°]+(?:\^?[-+]?\d+)?(?:\s*[/·⋅]\s*[A-Za-zμµΩÅ%°]+(?:\^?[-+]?\d+)?)*)')


def normalize(value):
    text = unicodedata.normalize('NFKC', str(value)).replace('−','-')
    return re.sub(r'\s+', ' ', text).strip()


def number(text):
    raw = normalize(text).replace(',','').replace(' ','')
    return float(re.sub(r'[×x*]10\^?\(?([-+]?\d+)\)?', r'e\1', raw))


def match_value(item, paragraphs):
    """A user-supplied quote narrows the search but can never provide evidence by itself."""
    source = normalize(paragraphs)
    quote = normalize(item.get('quote') or '')
    if quote:
        pieces = [x.strip() for x in re.split(r'\.\.\.|…', quote) if x.strip()]
        remaining = source
        for piece in pieces:
            if piece not in remaining:
                return {'verified':False,'reason':'The supplied quotation is absent from its cited passage.'}
            remaining = remaining.split(piece,1)[1]
        source = ' / '.join(pieces)
    try:
        wanted = number(item.get('value'))
    except (TypeError,ValueError,OverflowError):
        return {'verified':False,'reason':'Cannot parse the claimed reading.'}
    unit = normalize(item.get('unit') or '')
    try:
        scale,dimension = fx.parse_unit(unit)
    except ValueError:
        return {'verified':False,'reason':'Unrecognized requested unit.'}
    for match in NUMBER.finditer(source):
        token = match.group().strip()
        measured = number(token)
        if not math.isfinite(measured):
            continue
        suffix = UNIT.match(source,match.end())
        printed = suffix.group(1) if suffix else ''
        try:
            if not printed or not unit:
                raise ValueError('Value only')
            factor,physical = fx.parse_unit(printed)
            celsius=('°C','℃','degC')
            if (unit in celsius) != (printed in celsius):
                # Offset-temperature conversions require an explicit absolute/interval interpretation.
                if item.get('temperature') not in ('absolute','difference'):
                    continue
                if item['temperature']=='absolute':
                    measured += 273.15 if printed in celsius else -273.15
            verified = physical==dimension and math.isclose(measured*factor,wanted*scale,rel_tol=1e-10)
            kind = 'signed_value_and_unit'
        except ValueError:
            verified = math.isclose(measured,wanted,rel_tol=1e-10)
            kind = 'signed_value_only'
        if verified:
            return {'verified':True,'match':kind,'printed':token,'inline_unit':printed if kind.endswith('and_unit') else ''}
    return {'verified':False,'reason':'No signed matching reading in the cited text. Supply the exact value, unit and source location.'}
