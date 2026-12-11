"""Experimental blend registry and display-space reference. Production gates unchanged.

Existing seven HandOff modes use the authoritative core.merge.over implementation.
Additional separable modes use explicit SDR definitions (W3C compositing-1 where
applicable). No suffix recognition is expanded until backend parity is measured.
"""
import numpy as np
from ..core.merge import over

CORE = ('normal','multiply','screen','add','overlay','darken','lighten')
VSE = dict(normal='ALPHA_OVER', multiply='MULTIPLY', screen='SCREEN', add='ADD',
           overlay='OVERLAY', darken='DARKEN', lighten='LIGHTEN',
           subtract='SUBTRACT', difference='DIFFERENCE', exclusion='EXCLUSION',
           color_burn='BURN', linear_burn='LINEAR_BURN', color_dodge='DODGE',
           soft_light='SOFT_LIGHT', hard_light='HARD_LIGHT', vivid_light='VIVID_LIGHT',
           linear_light='LINEAR_LIGHT', pin_light='PIN_LIGHT', hue='HUE',
           saturation='SATURATION', color='COLOR', value='VALUE')
SEPARABLE = tuple(m for m in VSE if m not in ('hue','saturation','color','value'))

def rgb_blend(mode,b,f):
    if mode=='normal': return f
    if mode=='multiply': return b*f
    if mode=='screen': return 1-(1-b)*(1-f)
    if mode=='add': return b+f
    if mode=='overlay': return np.where(b<=.5,2*b*f,1-2*(1-b)*(1-f))
    if mode=='darken': return np.minimum(b,f)
    if mode=='lighten': return np.maximum(b,f)
    if mode=='subtract': return b-f
    if mode=='difference': return abs(b-f)
    if mode=='exclusion': return b+f-2*b*f
    if mode=='color_burn': return np.where(b>=1,1,np.where(f<=0,0,1-np.minimum(1,(1-b)/np.maximum(f,1e-12))))
    if mode=='color_dodge': return np.where(b<=0,0,np.where(f>=1,1,np.minimum(1,b/np.maximum(1-f,1e-12))))
    if mode=='linear_burn': return np.maximum(0,b+f-1)
    if mode=='hard_light': return rgb_blend('overlay',f,b)
    if mode=='soft_light':
        d=np.where(b<=.25,((16*b-12)*b+4)*b,np.sqrt(np.maximum(0,b)))
        return np.where(f<=.5,b-(1-2*f)*b*(1-b),b+(2*f-1)*(d-b))
    if mode=='vivid_light': return np.where(f<=.5,rgb_blend('color_burn',b,2*f),rgb_blend('color_dodge',b,2*f-1))
    if mode=='linear_light': return np.clip(b+2*f-1,0,1)
    if mode=='pin_light': return np.where(f<=.5,np.minimum(b,2*f),np.maximum(b,2*f-1))
    raise ValueError(f'No numerical reference for {mode}')

def composite(back,front,mode,opacity=1.):
    front=np.asarray(front,np.float32).copy(); back=np.asarray(back,np.float32)
    front[...,3]*=opacity
    if mode in CORE: return over(back,front,mode)
    a=np.clip(front[...,3:4],0,1); b=np.clip(back[...,3:4],0,1)
    f=front[...,:3]; d=back[...,:3]
    alpha=a+b*(1-a)
    p=f*a*(1-b)+d*b*(1-a)+rgb_blend(mode,d,f)*a*b
    return np.concatenate((np.where(alpha>1e-8,p/np.maximum(alpha,1e-8),0),alpha),axis=-1)

def srgb_decode(v):
    return np.where(v<=.04045,v/12.92,((np.maximum(v,0)+.055)/1.055)**2.4)

def srgb_encode(v):
    return np.where(v<=.0031308,12.92*v,1.055*np.maximum(v,0)**(1/2.4)-.055)

def fixture(depth):
    """All pairwise alpha combinations, with RGB extremes and asymmetric colours."""
    n=255 if depth==8 else 65535
    colours=np.array([[0,0,0],[1,1,1],[.21,.68,.43],[.77,.13,.32],[.5,.5,.5],[.95,.28,.72],[.03,.45,.91],[.25,.75,.5]])
    levels=np.array([0,.0625,.25,.5,.75,.9375,1])
    back=np.zeros((len(levels)**2,len(colours)**2,4),np.float32);front=back.copy()
    for y,(a,b) in enumerate((a,b) for a in levels for b in levels):
        for x,(c,d) in enumerate((c,d) for c in colours for d in colours):
            back[y,x]=[*c,a];front[y,x]=[*d,b]
    return tuple(np.rint(v*n)/n for v in (back,front))

def metrics(actual,expected,depth):
    """Compare visible straight samples AND premultiplied display RGB and alpha."""
    n=255 if depth==8 else 65535
    a=np.rint(np.clip(actual,0,1)*n).astype(np.int32); b=np.rint(np.clip(expected,0,1)*n).astype(np.int32)
    if a.shape!=b.shape: raise ValueError(f'Render dimensions differ: {a.shape} vs {b.shape}')
    delta=abs(a-b); visible=(a[...,3]>0)|(b[...,3]>0)
    alpha=delta[...,3]; rgb=delta[...,:3][visible]
    # Work in normalized values to avoid integer overflow.
    p=abs(a[...,:3].astype(np.float64)*a[...,3:4]/n-b[...,:3].astype(np.float64)*b[...,3:4]/n)
    return dict(max_alpha=int(alpha.max(initial=0)),max_visible_rgb=int(rgb.max(initial=0)),
                max_premultiplied_rgb=float(p.max(initial=0)),mean_premultiplied_rgb=float(p.mean()),
                alpha_differing_pixels=int(np.count_nonzero(alpha)),
                visible_rgb_differing_samples=int(np.count_nonzero(rgb)),
                hidden_rgb_differing_samples=int(np.count_nonzero(delta[...,:3][~visible])),
                exact_visible=not bool(np.any(alpha) or np.any(rgb)))
