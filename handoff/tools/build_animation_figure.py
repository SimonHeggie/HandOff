"""Build the manual animation diagram from a real Hatshepsut OCA ZIP.

No Blender screenshot is simulated. Each crop is placed on the original OCA
canvas using its saved centre and dimensions, then scaled uniformly for display.
"""
import argparse
import io
import json
from pathlib import Path, PurePosixPath
import zipfile
from PIL import Image, ImageDraw, ImageFont


def build(archive, output):
    with zipfile.ZipFile(archive) as z:
        doc_name = next(n for n in z.namelist() if n.endswith('/Character.oca'))
        doc = json.loads(z.read(doc_name))
        def leaves(nodes):
            for node in nodes:
                if node.get('childLayers'):
                    yield from leaves(node['childLayers'])
                elif node.get('frames'):
                    yield node
        layer = next(n for n in leaves(doc['layers']) if n['name'] == 'ForeArm_L')
        frames = layer['frames'][:3]
        assert len(frames) == 3
        w, h = doc['width'], doc['height']
        canvas = Image.new('RGB', (1160, 675), '#16212d')
        draw = ImageDraw.Draw(canvas)
        def font(size, bold=False):
            try:
                return ImageFont.truetype('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf', size)
            except OSError:
                return ImageFont.load_default()
        def label(x,y,s,size=20,fill='#edf2f6',bold=False):
            draw.text((x,y),s,font=font(size,bold),fill=fill)
        label(35,25,'ForeArm_L: frame artwork and canvas position',30,bold=True)
        label(35,68,'Hatshepsut · actual OCA layer assets',20,fill='#b9c6d3')
        for i,frame in enumerate(frames):
            x=35+i*377; y=112
            draw.rounded_rectangle((x,y,x+343,y+492),radius=12,fill='#20303f',outline='#506273')
            scale=min(310/w,365/h); dw,dh=round(w*scale),round(h*scale)
            ox=x+(343-dw)//2; oy=y+25
            checker=Image.new('RGBA',(w,h),'#293744'); cd=ImageDraw.Draw(checker)
            for yy in range(0,h,24):
                for xx in range(0,w,24):
                    if (xx//24+yy//24)%2==0:cd.rectangle((xx,yy,xx+23,yy+23),fill='#344858')
            path=str(PurePosixPath(doc_name).parent/frame['fileName'])
            with Image.open(io.BytesIO(z.read(path))) as im: art=im.convert('RGBA')
            assert art.size==(frame['width'],frame['height'])
            px,py=frame['position']; left=round(px-art.width/2); top=round(py-art.height/2)
            checker.alpha_composite(art,(left,top))
            canvas.paste(checker.resize((dw,dh),Image.Resampling.LANCZOS).convert('RGB'),(ox,oy))
            box=(ox+round(left*scale),oy+round(top*scale),ox+round((left+art.width)*scale),oy+round((top+art.height)*scale))
            draw.rectangle(box,outline='#edc279',width=2)
            label(x+18,y+405,f"Frame {frame['frameNumber']}  ·  {art.width} × {art.height} px",19,bold=True)
            label(x+18,y+439,f'Centre: ({px:g}, {py:g})',18,fill='#b9c6d3')
        label(35,628,f'Canvas: {w} × {h} px. Gold outlines mark the retained cropped image bounds.',20,fill='#b9c6d3')
        output=Path(output);output.parent.mkdir(parents=True,exist_ok=True);canvas.save(output)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args();build(args.archive,args.output)
