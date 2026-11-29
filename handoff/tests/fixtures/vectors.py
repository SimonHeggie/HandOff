"""Reusable vector artwork with linked identities, transforms and paint."""
from handoff.formats.svg.instances import multiply, _basis


def artwork(name='Original', transform=(1,0,0,1,0,0), family='data', stroke=False, gradient=False):
    a,b,c,d,e,f=transform
    points=[dict(co=(a*x+c*y+e,b*x+d*y+f)) for x,y in [(10,10),(30,10),(30,30),(10,30)]]
    shape=dict(type='POLY',cyclic=True,points=points,fill_id=1,fill='#4080b0',fill_opacity=1,
               stroke='#102030' if stroke else '',stroke_opacity=1,width=2*math_scale(transform),material_index=0)
    if gradient:
        shape['fill_gradient']=dict(kind='RADIAL',matrix=multiply(transform,[20,0,0,20,10,10]),
              interpolation='LINEAR',color_mode='RGB',stops=[dict(position=0,color='#ffffff',opacity=1),dict(position=1,color='#000000',opacity=.3)])
    return dict(name=name,layers=[dict(name='Ink',opacity=.5,blend_mode='REGULAR',strokes=[shape])],
                svg_instance=dict(key=family,config='same-material',basis=_basis([p['co'] for p in points])))


def math_scale(matrix):
    return (matrix[0]**2+matrix[1]**2)**.5


def point(x, y, left=None, right=None):
    return {'co': (x,y), 'left': left, 'right': right}
