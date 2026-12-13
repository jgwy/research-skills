"""Resolve a layout inside its original master and record the actual presentation relationship."""
from collections import defaultdict


def words(value):
    return ' '.join(str(value).casefold().split())


def identity(master):
    return master._element.cSld.get('name') or ''


def imprint(master):
    items=[]
    for shape in master.shapes:
        if shape.is_placeholder or not shape.has_text_frame:
            continue
        text=' '.join(shape.text.split())
        if text:
            items.append(text)
    return items


def describe(layout):
    master=layout.slide_master
    return dict(master=identity(master),master_part=str(master.part.partname),
                layout=layout.name,layout_part=str(layout.part.partname),master_text=imprint(master))


def select_master(layout, selector):
    info=describe(layout)
    if isinstance(selector, str):
        return words(selector) in {words(info['master']), words(info['master_part'])}
    if not isinstance(selector,dict) or not selector or not set(selector)<={'name','part','contains'}:
        raise ValueError('Use a master name, its /ppt/slideMasters/ part, or a name/part/contains selector.')
    return (('name' not in selector or words(selector['name'])==words(info['master'])) and
            ('part' not in selector or words(selector['part'])==words(info['master_part'])) and
            ('contains' not in selector or any(words(selector['contains']) in words(s) for s in info['master_text'])))


def resolve(prs, entries, ordered, constraints):
    by_name=defaultdict(list)
    for master in prs.slide_masters:
        for layout in master.slide_layouts:
            by_name[words(layout.name)].append(layout)
    per_page=constraints.get('ordered_masters') or []
    if per_page and len(per_page)!=len(entries):
        raise ValueError('Required master sequence and slide sequence have different lengths.')
    if ordered and len(ordered)!=len(entries):
        raise ValueError('Required layout sequence and slide sequence have different lengths.')
    result=[]
    for index,entry in enumerate(entries):
        requested=entry.get('layout') or (ordered[index] if ordered else None)
        if ordered and words(requested)!=words(ordered[index]):
            raise ValueError(f'Slide {index+1} must use layout {ordered[index]!r}.')
        choices=list(by_name.get(words(requested),[]))
        constraints_here=[per_page[index] if per_page else constraints.get('master'),entry.get('master')]
        for selector in constraints_here:
            if selector is not None:choices=[layout for layout in choices if select_master(layout,selector)]
        if entry.get('layout_part'):
            choices=[layout for layout in choices if str(layout.part.partname)==entry['layout_part']]
        if entry.get('template_layout_from') is not None:
            number=entry['template_layout_from']
            if type(number) is not int or not 1<=number<=len(prs.slides):
                raise ValueError('template_layout_from must name an existing one-based template slide.')
            exemplar=prs.slides[number-1].slide_layout
            choices=[layout for layout in choices if layout.part is exemplar.part]
        if len(choices)!=1:
            options=[(identity(x.slide_master),str(x.slide_master.part.partname),str(x.part.partname))
                     for x in by_name.get(words(requested),[])]
            raise ValueError(f'Slide {index+1}: {len(choices)} matching layouts for {requested!r}. '
                             f'Choose the required master, layout_part, or template_layout_from. Available: {options}')
        result.append(choices[0])
    return result
