"""Compose an edited talk using original slide identities and explicit new pages."""
import csv
from pathlib import Path

from pptx.dml.color import RGBColor

import builder as B
from chart_source import read_csv
from category_axis import align_axis
from xy_revision import get_slide, source_series


def choose_layout(deck, spec):
    if 'layout_from' in spec:
        return get_slide(deck, spec['layout_from']).slide_layout
    if spec.get('layout'):
        matches = [layout for master in deck.slide_masters for layout in master.slide_layouts
                   if layout.name == spec['layout']]
        if len(matches) != 1:
            raise ValueError('Specify layout_from using an original slide with the desired design.')
        return matches[0]
    return B.pick_layout(deck, 'content', 'visual' if 'chart' in spec or 'table' in spec else 'text')


def read_chart(spec, folder):
    """Convert the selected source into the existing builder's native chart schema."""
    chart = dict(spec)
    if chart.get('type', 'column') not in B.CHART_TYPES:
        raise ValueError(f"Choose a chart type from {list(B.CHART_TYPES)}.")
    if 'csv' in spec:
        if spec.get('type') == 'scatter':
            series = source_series(spec, folder)
            chart['series'] = [{'name':name, 'x':[x for x,y in pairs if y is not None],
                                'values':[y for x,y in pairs if y is not None]} for name,pairs in series.items()]
        else:
            _, header, labels, columns = read_csv(folder / spec['csv'])
            chart['categories'] = labels
            chart['series'] = [{'name':name,'values':values} for name,values in zip(header[1:],columns)]
    if not chart.get('series'):
        raise ValueError('No series supplied for a new native chart.')
    for series in chart['series']:
        keys = series.get('x') if chart.get('type')=='scatter' else chart.get('categories')
        if not keys or len(keys)!=len(series.get('values',series.get('y',[]))):
            raise ValueError('Provide one value or explicit missing entry for each chart category or X observation.')
    return chart


def insert_slide(deck, spec, folder):
    if not spec.get('title') or not spec.get('source'):
        raise ValueError('Each inserted page needs a claim title and an evidence locator.')
    layout = choose_layout(deck,spec)
    slide = deck.slides.add_slide(layout)
    title = B.find_title(slide)
    heading = [(spec['title'],0)]
    if title is not None:
        _,_,width,height = B.box_of(title,deck)
        size, fits = B.fit_size(heading,B.inherited_size(title,True),width,height,18,title=True)
        if not fits:
            raise ValueError('Shorten the new heading to fit the inherited title area.')
        B.set_paragraphs(title.text_frame,heading,size=size)
    else:
        W,H = deck.slide_width,deck.slide_height
        B.add_textbox(slide,(int(.06*W),int(.04*H),int(.88*W),int(.13*H)),heading,26,bold_first=True).name='Title'
    areas = B.content_area(slide,deck,layout)
    x,y,w,h = max(areas, key=lambda box:box[2]*box[3])
    for placeholder in list(B.content_phs(slide)):
        B.remove_shape(placeholder)
    if spec.get('caption'):
        cap = min(int(.14*deck.slide_height),int(.25*h))
        note=[(spec['caption'],0)]
        size, fits=B.fit_size(note,15,w,cap,12)
        if not fits:
            raise ValueError('Shorten the slide caption or move detail into notes.')
        B.add_textbox(slide,(x,y+h-cap,w,cap),note,size).name='Finding'
        h -= cap
    kinds = [kind for kind in ('chart','table','body') if spec.get(kind)]
    if not kinds:
        raise ValueError('Supply chart, table or body content on the inserted slide.')
    if len(kinds)>2:
        raise ValueError('Separate the three content blocks across multiple slides.')
    if len(kinds)==2:
        gap = int(w*.04)
        split = int((w-gap)*.54)
        panels = [(x,y,split,h),(x+split+gap,y,w-split-gap,h)]
        if len(areas)==2 and not spec.get('caption'):
            panels = sorted(areas)
    else:
        panels = [(x,y,w,h)]
    linked=[]
    for kind, region in zip(kinds,panels):
        section=spec[kind]
        if isinstance(section,dict) and section.get('csv'):
            linked.append(Path(section['csv']).name)
        if kind=='chart':
            chart = read_chart(section,folder)
            if section.get('quantity'):
                unit=section.get('unit')
                chart['unit']=section['quantity']+(f' ({unit})' if unit else '')
            placed = B.add_chart(slide,chart,region)
            if section.get('axis') or section.get('data_format'):
                align_axis(placed.chart,section)
            placed.name=section.get('name','Measurement chart')
            for series in placed.chart.series:
                color=section.get('colors',{}).get(series.name)
                if color:
                    series.format.fill.solid()
                    series.format.fill.fore_color.rgb=RGBColor.from_string(color.lstrip('#'))
        elif kind=='table':
            table = dict(section)
            if 'csv' in section:
                with (folder/section['csv']).open(encoding='utf-8-sig',newline='') as stream:
                    data=list(csv.reader(stream))
                if len(data)<2 or any(len(row)!=len(data[0]) for row in data):
                    raise ValueError('A new table needs a header and rectangular data.')
                table.update(header=data[0],rows=data[1:])
            placed,size = B.add_table(slide,table,region)
            if placed.width>region[2] or placed.height>region[3]:
                raise ValueError('The table exceeds its layout area. Split the rows or reduce the number of columns.')
            placed.name=table.get('name','Measurement table')
            if table.get('header_fill'):
                for cell in placed.table.rows[0].cells:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb=RGBColor.from_string(table['header_fill'].lstrip('#'))
            if table.get('center_vertically') and placed.height<region[3]:
                placed.top += (region[3]-placed.height)//2
        else:
            body=[section] if isinstance(section,str) else section
            paragraphs=B.parse_bullets(body)
            size,fits=B.fit_size(paragraphs,20,region[2],region[3],14)
            if not fits:
                raise ValueError('The added body text exceeds its content slot.')
            B.add_textbox(slide,region,paragraphs,size).name='Explanation'
    if spec.get('footer') or spec.get('numbered'):
        B.clone_footers(slide,layout,spec.get('footer'),
                        (['FOOTER'] if spec.get('footer') else []) +
                        (['SLIDE_NUMBER'] if spec.get('numbered') else []))
    B.set_notes(slide,spec.get('notes'))
    return linked


def compose(deck, plan, folder, receipts):
    """Existing edits are resolved against the input deck. Only their final display indices change."""
    original = list(deck.slides)
    original_refs = list(deck.slides._sldIdLst)
    all_ids = set(range(1,len(original)+1))
    protected = set(plan.get('protected',[]))
    removed = set(plan.get('remove',[]))
    order = plan.get('order',[n for n in sorted(all_ids) if n not in removed])
    if not order:
        raise ValueError('A presentation must retain or insert at least one slide.')
    indices = [entry for entry in order if type(entry) is int]
    if len(indices)!=len(set(indices)) or sorted(indices)!=sorted(all_ids-removed) or not removed<=all_ids:
        raise ValueError('Use each retained original once and explicitly list all removed original pages.')
    if not protected<=set(indices):
        raise ValueError('A protected page cannot be removed.')
    locations={entry:position for position,entry in enumerate(order,1) if type(entry) is int}
    for row in receipts:
        n=row['slide']
        if n not in locations or n in protected:
            raise ValueError(f'Original slide {n} cannot be edited under this plan.')
        row.update(original_slide=n,slide=locations[n])
    removed_parts={original[i-1].part for i in removed}
    for n in indices:
        for relation in original[n-1].part.rels.values():
            if not relation.is_external and relation.target_part in removed_parts:
                raise ValueError(f'Original slide {n} links to a removed slide. Resolve that link first.')
    final_refs=[]
    origins=[]
    for i,item in enumerate(order,1):
        if type(item) is int:
            final_refs.append(original_refs[item-1])
            origins.append(item)
        elif isinstance(item,dict):
            item={'source':plan.get('source'),**item}
            if 'layout_from' in item and item['layout_from'] not in all_ids:
                raise ValueError('layout_from must reference an original slide number.')
            assets=insert_slide(deck,item,folder)
            final_refs.append(deck.slides._sldIdLst[-1])
            origins.append(None)
            receipts.append({'slide':i, 'change':'Inserted an editable slide',
                             'source':item['source'],'source_tables':assets})
        else:
            raise ValueError('Each order entry must be an original page number or an inserted-slide object.')
    B.reorder(deck,final_refs)
    return {'origins':origins,'removed':sorted(removed),'protected':sorted(protected),
            'original_ids':[int(node.id) for node in original_refs],
            'final_ids':[int(node.id) for node in final_refs]}
