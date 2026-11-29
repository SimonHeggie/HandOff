"""Render documentation diagrams from real exports using SVG and CairoSVG.

This creates labelled diagrams, not fabricated Blender screenshots. Original
artwork is read-only. Masters/provenance stay outside the installed package.
"""
import argparse
import base64
from html import escape
import json
from pathlib import Path
import struct
import subprocess
import cairosvg
import sys


def dimensions(path):
    with path.open('rb') as stream:
        assert stream.read(8) == b'\x89PNG\r\n\x1a\n'
        stream.seek(16)
        return struct.unpack('>II', stream.read(8))


def build(project, validation, output, masters):
    output.mkdir(parents=True, exist_ok=True); masters.mkdir(parents=True, exist_ok=True)
    portrait = project/'PNG Still/Character.png'
    head = project/'OCA/Character/Body-Head/Head_00000.png'
    arm = project/'OCA/Character/ForeArm_R/ForeArm_R_00000.png'
    shine = project/'OCA/Character/FX-Shine/Shine/Shine_00000.png'
    vectors = sorted((project/'PSD/Character.assets').glob('shine-*.svg'))
    assert vectors, 'No existing shine SVG available'
    preview = masters/'shine-source.png'
    cairosvg.svg2png(url=str(vectors[0]),write_to=str(preview))
    from PIL import Image
    def bounds(path):
        with Image.open(path) as image:
            return image.getchannel('A').getbbox() or (0,0,*image.size)
    def text(x,y,value,size=22,fill='#edf2f6',weight=400):
        return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}">{escape(str(value))}</text>'
    def box(x,y,w,h,fill='#20303f'):
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill}" stroke="#506273"/>'
    def image(path,x,y,w,h,crop=False):
        uri='data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode('ascii')
        if crop:
            l,t,r,b=bounds(path)
            return f'<svg x="{x}" y="{y}" width="{w}" height="{h}" viewBox="{l} {t} {r-l} {b-t}"><image xlink:href="{uri}" width="{dimensions(path)[0]}" height="{dimensions(path)[1]}"/></svg>'
        return f'<image xlink:href="{uri}" x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="xMidYMid meet"/>'
    def arrow(x1,y,x2):
        return f'<path d="M{x1} {y}H{x2}" stroke="#86d8c7" stroke-width="4" marker-end="url(#arrow)"/>'
    def render(name,body,height=570):
        svg=f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="1160" height="{height}" viewBox="0 0 1160 {height}">
<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M0 0L9 5L0 10" fill="none" stroke="#86d8c7" stroke-width="1.4"/></marker>
<pattern id="checker" width="24" height="24" patternUnits="userSpaceOnUse"><rect width="24" height="24" fill="#293744"/><path d="M0 0h12v12H0zM12 12h12v12H12z" fill="#344858"/></pattern></defs>
<rect width="1160" height="{height}" fill="#16212d"/><g font-family="DejaVu Sans,sans-serif">{body}</g></svg>'''
        master=masters/(name+'.svg'); master.write_text(svg)
        cairosvg.svg2png(url=str(master),write_to=str(output/(name+'.png')))
    body=text(34,48,'From rendered artwork to useful documents',30,weight=700)
    body+=box(34,80,265,420)+image(portrait,50,96,233,350)+text(60,478,'Hatshepsut artwork',19)
    body+=arrow(315,280,372)+box(390,110,325,345)+text(414,153,'File Output inputs',24,weight=700)
    for i,label in enumerate(('Head','ForeArm_R','Shine.overlay')):
        body+=box(412,180+i*75,280,53,'#293f50')+text(430,215+i*75,label,21)
    body+=arrow(730,280,788)
    for i,(name,label) in enumerate((('.PSD','Layers'),('.SVG','Paths + pixel fallback'),('.OCA','Layers + frames'))):
        body+=box(815,105+i*132,308,105)+text(840,143+i*132,name,26,weight=700)+text(840,178+i*132,label,18)
    body+=text(36,540,'Diagram: inputs choose the artwork; destination settings choose its published form.',19,fill='#b9c6d3')
    render('export-workflow',body)
    body=text(34,48,'A folder is not a paint layer',30,weight=700)
    for y,group,layer,path in ((90,'Body-Head','Head',head),(325,'ForeArm_R','ForeArm_R',arm)):
        body+=box(34,y,490,195)+text(58,y+40,'Folder: '+group,23,weight=700)+text(88,y+92,'└  Artwork: '+layer,22)+text(58,y+151,'Names can match. Their roles differ.',17,fill='#b9c6d3')
        body+=arrow(545,y+95,608)+box(635,y,487,195,'url(#checker)')+image(path,650,y+12,457,170,True)
    render('collection-layers',body)
    w,h=dimensions(arm);l,t,r,b=bounds(arm);bw,bh=r-l,b-t;scale=430/h
    body=text(34,48,'Trim the empty border, keep the same placement',28,weight=700)
    x,y=100,100;dw,dh=w*scale,h*scale
    body+=box(x,y,dw,dh,'url(#checker)')+image(arm,x,y,dw,dh)
    body+=f'<rect x="{x+l*scale}" y="{y+t*scale}" width="{bw*scale}" height="{bh*scale}" fill="none" stroke="#edc279" stroke-width="3" stroke-dasharray="8 5"/>'
    body+=text(62,575,f'Full raster: {w} × {h}',22)
    body+=arrow(460,300,560)+box(610,180,480,290,'url(#checker)')+image(arm,625,195,450,260,True)
    body+=text(620,520,f'Occupied alpha: {bw} × {bh}',22)
    body+=text(620,555,f'Centre stays at ({(l+r)/2:g}, {(t+b)/2:g})',20)
    body+=text(34,625,'Right: crop illustration. OCA stores the frame centre so the arm does not jump.',18,fill='#b9c6d3')
    render('alpha-trimming',body,660)
    body=text(34,48,'The same artwork, different editing',30,weight=700)
    for x,title,path,note in ((34,'SVG source',preview,'Supported paths and gradients remain editable.'),(600,'PNG preview',preview,'This SVG preview is pixels, not editable paths.')):
        body+=box(x,85,525,350,'url(#checker)')+image(path,x+22,105,480,305,True)
        body+=text(x+18,475,title,26,weight=700)+text(x+18,515,note,16,fill='#b9c6d3')
    render('vector-raster',body)
    # The animation figure is generated separately from a real OCA archive:
    # python tools/build_animation_figure.py Character.oca.zip manual/images/animation-frames.png
    # Do not replace it with the synthetic validation fixture.
    provenance={'artwork':'Hatshepsut project exports provided by Simon Heggie','sources':[str(x) for x in (portrait,head,arm,shine,vectors[0])],
                'forearm_canvas':[w,h],'forearm_alpha_bounds':[l,t,r,b],'method':'SVG layout rendered by CairoSVG; PNG comparison is a preview of the same SVG, not a verified Blender fallback; no AI-generated UI or altered source files'}
    (masters/'provenance.json').write_text(json.dumps(provenance,indent=2))
    (output/'CREDITS.md').write_text('# Manual images\n\nHatshepsut example artwork was supplied by Simon Heggie. Diagrams use actual exported artwork; the animation illustration uses actual Hatshepsut OCA ForeArm_L frame assets. These illustrations do not change the source artwork’s licence. No image is presented as a Blender UI screenshot.\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,required=True)
    parser.add_argument('--validation',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--masters',type=Path,required=True)
    args=parser.parse_args();build(args.project,args.validation,args.output,args.masters)
